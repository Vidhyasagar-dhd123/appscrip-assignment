import uuid
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import authenticate_device
from app.infrastructure.database import get_db
from app.models import Device
from app.schemas.events import (
    BatchIngestRequest,
    BatchIngestResponse,
    EventHistoryResponse,
    EventIngestOutcome,
    EventIngestRequest,
)
from app.services.ingestion_service import (
    ingest_batch_events,
    ingest_single_event,
    list_events,
)

router = APIRouter(prefix="/api/v1", tags=["events"])


@router.post(
    "/events",
    response_model=EventIngestOutcome,
    status_code=status.HTTP_202_ACCEPTED,
)
async def post_event(
    payload: EventIngestRequest,
    device: Device = Depends(authenticate_device),
) -> EventIngestOutcome:
    """Authenticate device, validate event, and enqueue idempotently to Redis Streams."""
    return await ingest_single_event(device, payload)


@router.post(
    "/events/batch",
    response_model=BatchIngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def post_event_batch(
    payload: BatchIngestRequest,
    device: Device = Depends(authenticate_device),
) -> BatchIngestResponse:
    """Authenticate device and validate/enqueue a bounded batch with per-event outcomes."""
    return await ingest_batch_events(device, payload.events)


@router.get("/events", response_model=EventHistoryResponse)
async def get_events(
    device_id: uuid.UUID | None = Query(default=None),
    event_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db),
) -> EventHistoryResponse:
    """Query persisted event history."""
    return await list_events(
        session,
        device_id=device_id,
        event_type=event_type,
        limit=limit,
        offset=offset,
    )
