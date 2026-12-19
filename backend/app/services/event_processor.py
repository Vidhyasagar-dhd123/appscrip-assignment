from datetime import datetime, timezone
from typing import Any
import uuid
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Device, DeviceEvent, Location, Outbox
from app.services.rule_engine import evaluate_rules_for_event


async def process_stream_envelope(
    session: AsyncSession,
    envelope: dict[str, Any],
    *,
    stream_id: str,
) -> bool:
    """
    Persist a validated stream event idempotently, evaluate matching rules, and record outbox messages.
    Returns True if the event was newly inserted, False if it was already persisted.
    """
    event_id = uuid.UUID(str(envelope["event_id"]))
    device_id = uuid.UUID(str(envelope["device_id"]))
    event_type = str(envelope["event_type"])
    event_timestamp = datetime.fromisoformat(str(envelope["event_timestamp"]))
    received_at = datetime.fromisoformat(str(envelope["received_at"]))
    sequence_number = envelope.get("sequence_number")
    payload = envelope.get("payload") or {}

    insert_stmt = (
        pg_insert(DeviceEvent)
        .values(
            id=uuid.uuid4(),
            event_id=event_id,
            device_id=device_id,
            event_type=event_type,
            event_timestamp=event_timestamp,
            received_at=received_at,
            sequence_number=sequence_number,
            payload=payload,
            processing_metadata={"stream_id": stream_id, "processed_at": datetime.now(timezone.utc).isoformat()},
        )
        .on_conflict_do_nothing(index_elements=["event_id"])
    )
    result = await session.execute(insert_stmt)
    inserted = (result.rowcount or 0) > 0

    if inserted:
        device = await session.get(Device, device_id)
        if device is not None:
            location = await session.get(Location, device.location_id)
            ev_obj = DeviceEvent(
                id=event_id,
                event_id=event_id,
                device_id=device_id,
                event_type=event_type,
                event_timestamp=event_timestamp,
                received_at=received_at,
                sequence_number=sequence_number,
                payload=payload,
            )
            await evaluate_rules_for_event(
                session,
                device=device,
                location=location,
                event=ev_obj,
            )

        outbox_stmt = (
            pg_insert(Outbox)
            .values(
                id=uuid.uuid4(),
                message_key=f"event.processed:{event_id}",
                topic="event.processed",
                payload={
                    "event_id": str(event_id),
                    "device_id": str(device_id),
                    "device_key": envelope.get("device_key"),
                    "event_type": event_type,
                    "event_timestamp": event_timestamp.isoformat(),
                    "received_at": received_at.isoformat(),
                    "payload": payload,
                },
                status="pending",
                attempts=0,
                created_at=datetime.now(timezone.utc),
            )
            .on_conflict_do_nothing(index_elements=["message_key"])
        )
        await session.execute(outbox_stmt)

    await session.commit()
    return inserted
