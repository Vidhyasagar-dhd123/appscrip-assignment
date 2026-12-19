from datetime import datetime, timezone
from typing import Any
import uuid
from fastapi import HTTPException, status
from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.infrastructure.redis_streams import enqueue_event_idempotent
from app.models import Device, DeviceEvent
from app.schemas.events import (
    BatchIngestResponse,
    BatchItemOutcome,
    EventHistoryItem,
    EventHistoryResponse,
    EventIngestOutcome,
    EventIngestRequest,
    validate_event_payload,
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _verify_device_match(device: Device, supplied_device_id: str | None) -> None:
    if supplied_device_id is None:
        return
    if supplied_device_id != device.device_key and supplied_device_id != str(device.id):
        raise ValueError(
            f"Body device_id '{supplied_device_id}' does not match authenticated device '{device.device_key}'"
        )


def _build_stream_envelope(
    *,
    device: Device,
    req: EventIngestRequest,
    normalized_payload: dict[str, Any],
    received_at: datetime,
) -> dict[str, Any]:
    return {
        "event_id": str(req.event_id),
        "device_id": str(device.id),
        "device_key": device.device_key,
        "event_type": req.event_type,
        "event_timestamp": _ensure_utc(req.event_timestamp).isoformat(),
        "received_at": received_at.isoformat(),
        "sequence_number": req.sequence_number,
        "payload": normalized_payload,
    }


async def ingest_single_event(
    device: Device,
    req: EventIngestRequest,
) -> EventIngestOutcome:
    """Validate a single event and enqueue it idempotently to Redis Streams."""
    try:
        _verify_device_match(device, req.device_id)
        normalized_payload = validate_event_payload(req.event_type, req.payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    received_at = datetime.now(timezone.utc)
    envelope = _build_stream_envelope(
        device=device,
        req=req,
        normalized_payload=normalized_payload,
        received_at=received_at,
    )

    try:
        enqueue_status, stream_id = await enqueue_event_idempotent(
            event_id=str(req.event_id),
            envelope=envelope,
        )
    except RedisError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Event queue unavailable: {exc}",
        ) from exc

    return EventIngestOutcome(
        event_id=req.event_id,
        device_key=device.device_key,
        event_type=req.event_type,
        status="duplicate" if enqueue_status == "duplicate" else "accepted",
        received_at=received_at,
        stream_id=stream_id,
    )


async def ingest_batch_events(
    device: Device,
    raw_events: list[dict[str, Any]],
) -> BatchIngestResponse:
    """Validate and enqueue a bounded batch, preserving per-event outcomes."""
    settings = get_settings()
    if len(raw_events) > settings.event_batch_max_size:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Batch size {len(raw_events)} exceeds maximum of {settings.event_batch_max_size}",
        )

    outcomes: list[BatchItemOutcome] = []
    accepted_count = 0
    duplicate_count = 0
    rejected_count = 0
    received_at = datetime.now(timezone.utc)

    for idx, raw_item in enumerate(raw_events):
        raw_event_id = str(raw_item.get("event_id")) if isinstance(raw_item, dict) and "event_id" in raw_item else None
        try:
            req = EventIngestRequest.model_validate(raw_item)
            _verify_device_match(device, req.device_id)
            normalized_payload = validate_event_payload(req.event_type, req.payload)
        except ValidationError as exc:
            rejected_count += 1
            outcomes.append(
                BatchItemOutcome(
                    index=idx,
                    event_id=raw_event_id,
                    status="rejected",
                    error_code="invalid_envelope",
                    error_detail=exc.errors()[0]["msg"],
                )
            )
            continue
        except ValueError as exc:
            rejected_count += 1
            outcomes.append(
                BatchItemOutcome(
                    index=idx,
                    event_id=raw_event_id,
                    status="rejected",
                    error_code="validation_failed",
                    error_detail=str(exc),
                )
            )
            continue

        envelope = _build_stream_envelope(
            device=device,
            req=req,
            normalized_payload=normalized_payload,
            received_at=received_at,
        )
        try:
            enqueue_status, stream_id = await enqueue_event_idempotent(
                event_id=str(req.event_id),
                envelope=envelope,
            )
        except RedisError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Event queue unavailable during batch processing: {exc}",
            ) from exc

        if enqueue_status == "duplicate":
            duplicate_count += 1
            outcomes.append(
                BatchItemOutcome(
                    index=idx,
                    event_id=str(req.event_id),
                    status="duplicate",
                    stream_id=stream_id,
                )
            )
        else:
            accepted_count += 1
            outcomes.append(
                BatchItemOutcome(
                    index=idx,
                    event_id=str(req.event_id),
                    status="accepted",
                    stream_id=stream_id,
                )
            )

    return BatchIngestResponse(
        total=len(raw_events),
        accepted_count=accepted_count,
        duplicate_count=duplicate_count,
        rejected_count=rejected_count,
        outcomes=outcomes,
    )


async def list_events(
    session: AsyncSession,
    *,
    device_id: uuid.UUID | None = None,
    event_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> EventHistoryResponse:
    """Return paginated persisted device events."""
    count_stmt = select(func.count()).select_from(DeviceEvent)
    stmt = (
        select(DeviceEvent, Device.device_key)
        .join(Device, DeviceEvent.device_id == Device.id)
        .order_by(desc(DeviceEvent.received_at))
        .limit(limit)
        .offset(offset)
    )
    if device_id is not None:
        count_stmt = count_stmt.where(DeviceEvent.device_id == device_id)
        stmt = stmt.where(DeviceEvent.device_id == device_id)
    if event_type:
        count_stmt = count_stmt.where(DeviceEvent.event_type == event_type)
        stmt = stmt.where(DeviceEvent.event_type == event_type)

    total = (await session.scalar(count_stmt)) or 0
    rows = (await session.execute(stmt)).all()
    items = [
        EventHistoryItem(
            id=ev.id,
            event_id=ev.event_id,
            device_id=ev.device_id,
            device_key=device_key,
            event_type=ev.event_type,
            event_timestamp=ev.event_timestamp,
            received_at=ev.received_at,
            sequence_number=ev.sequence_number,
            payload=ev.payload,
        )
        for ev, device_key in rows
    ]
    return EventHistoryResponse(items=items, total=total, limit=limit, offset=offset)
