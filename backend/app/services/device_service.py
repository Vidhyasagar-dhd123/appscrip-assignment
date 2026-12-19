import uuid
from sqlalchemy import Select, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Device, DeviceEvent, Location
from app.schemas.devices import (
    DeviceDetailResponse,
    DeviceEventSummary,
    DeviceRead,
    LocationRead,
)


async def list_locations(session: AsyncSession) -> list[LocationRead]:
    """Return all locations ordered by kind and name."""
    stmt = select(Location).order_by(Location.kind, Location.name)
    rows = (await session.execute(stmt)).scalars().all()
    return [LocationRead.model_validate(loc) for loc in rows]


def _to_device_read(device: Device, location: Location) -> DeviceRead:
    return DeviceRead(
        id=device.id,
        device_key=device.device_key,
        name=device.name,
        category=device.category,
        location_id=device.location_id,
        location_name=location.name,
        location_kind=location.kind,
        status=device.status,
        last_seen_at=device.last_seen_at,
        expected_interval_seconds=device.expected_interval_seconds,
        created_at=device.created_at,
        updated_at=device.updated_at,
    )


async def list_devices(
    session: AsyncSession,
    *,
    location_id: uuid.UUID | None = None,
    category: str | None = None,
    status: str | None = None,
    search: str | None = None,
) -> list[DeviceRead]:
    """List devices with optional location, category, status, and text filters."""
    stmt: Select[tuple[Device, Location]] = (
        select(Device, Location)
        .join(Location, Device.location_id == Location.id)
        .order_by(Location.kind, Location.name, Device.device_key)
    )
    if location_id is not None:
        stmt = stmt.where(Device.location_id == location_id)
    if category:
        stmt = stmt.where(Device.category == category)
    if status:
        stmt = stmt.where(Device.status == status)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Device.device_key.ilike(pattern),
                Device.name.ilike(pattern),
            )
        )

    rows = (await session.execute(stmt)).all()
    return [_to_device_read(device, location) for device, location in rows]


async def get_device_detail(
    session: AsyncSession,
    device_identifier: str,
    *,
    event_limit: int = 20,
) -> DeviceDetailResponse | None:
    """Fetch a single device by UUID or device_key along with recent events."""
    stmt = select(Device, Location).join(Location, Device.location_id == Location.id)
    try:
        parsed_uuid = uuid.UUID(device_identifier)
        stmt = stmt.where(Device.id == parsed_uuid)
    except ValueError:
        stmt = stmt.where(Device.device_key == device_identifier)

    row = (await session.execute(stmt)).first()
    if row is None:
        return None

    device, location = row
    events_stmt = (
        select(DeviceEvent)
        .where(DeviceEvent.device_id == device.id)
        .order_by(desc(DeviceEvent.received_at))
        .limit(event_limit)
    )
    events = (await session.execute(events_stmt)).scalars().all()

    base = _to_device_read(device, location)
    return DeviceDetailResponse(
        **base.model_dump(),
        recent_events=[
            DeviceEventSummary(
                id=ev.id,
                event_id=ev.event_id,
                event_type=ev.event_type,
                event_timestamp=ev.event_timestamp,
                received_at=ev.received_at,
                sequence_number=ev.sequence_number,
                payload=ev.payload,
            )
            for ev in events
        ],
    )
