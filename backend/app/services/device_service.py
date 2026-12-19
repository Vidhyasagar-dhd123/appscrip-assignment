from datetime import datetime, timezone
import secrets
import uuid
from fastapi import HTTPException, status
from sqlalchemy import Select, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import hash_device_secret
from app.models import Device, DeviceCredential, DeviceEvent, Location
from app.schemas.devices import (
    DeviceCreate,
    DeviceDetailResponse,
    DeviceEventSummary,
    DeviceProvisionResponse,
    DeviceRead,
    DeviceUpdate,
    LocationRead,
)
from app.services.audit_service import record_audit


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


async def register_device(
    session: AsyncSession,
    data: DeviceCreate,
    *,
    actor_login: str,
) -> DeviceProvisionResponse:
    """Register a new device, provision a one-time credential, and record an audit entry."""
    existing = (
        await session.execute(select(Device).where(Device.device_key == data.device_key))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Device key '{data.device_key}' already exists",
        )

    location = await session.get(Location, data.location_id)
    if location is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Location '{data.location_id}' not found",
        )

    now = datetime.now(timezone.utc)
    device = Device(
        device_key=data.device_key,
        name=data.name,
        category=data.category,
        location_id=data.location_id,
        status="online",
        last_seen_at=None,
        expected_interval_seconds=data.expected_interval_seconds,
        created_at=now,
        updated_at=now,
    )
    session.add(device)
    await session.flush()

    raw_secret = f"fw-{secrets.token_urlsafe(24)}"
    session.add(
        DeviceCredential(
            device_id=device.id,
            secret_hash=hash_device_secret(raw_secret),
            label="primary",
            enabled=True,
            created_at=now,
        )
    )

    await record_audit(
        session,
        actor_type="operator",
        actor_id=actor_login,
        action="device_registered",
        entity_type="device",
        entity_id=str(device.id),
        details={
            "device_key": device.device_key,
            "category": device.category,
            "location_id": str(device.location_id),
        },
    )
    await session.commit()
    await session.refresh(device)

    return DeviceProvisionResponse(
        device=_to_device_read(device, location),
        device_secret=raw_secret,
    )


async def update_device(
    session: AsyncSession,
    device_identifier: str,
    data: DeviceUpdate,
    *,
    actor_login: str,
) -> DeviceRead:
    """Update device metadata/configuration and record an audit entry."""
    stmt = select(Device)
    try:
        parsed_uuid = uuid.UUID(device_identifier)
        stmt = stmt.where(Device.id == parsed_uuid)
    except ValueError:
        stmt = stmt.where(Device.device_key == device_identifier)

    device = (await session.execute(stmt)).scalar_one_or_none()
    if device is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Device '{device_identifier}' not found",
        )

    changes: dict[str, dict[str, object]] = {}
    if data.name is not None and data.name != device.name:
        changes["name"] = {"from": device.name, "to": data.name}
        device.name = data.name
    if data.category is not None and data.category != device.category:
        changes["category"] = {"from": device.category, "to": data.category}
        device.category = data.category
    if data.location_id is not None and data.location_id != device.location_id:
        loc = await session.get(Location, data.location_id)
        if loc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Location '{data.location_id}' not found",
            )
        changes["location_id"] = {"from": str(device.location_id), "to": str(data.location_id)}
        device.location_id = data.location_id
    if (
        data.expected_interval_seconds is not None
        and data.expected_interval_seconds != device.expected_interval_seconds
    ):
        changes["expected_interval_seconds"] = {
            "from": device.expected_interval_seconds,
            "to": data.expected_interval_seconds,
        }
        device.expected_interval_seconds = data.expected_interval_seconds

    device.updated_at = datetime.now(timezone.utc)

    if changes:
        await record_audit(
            session,
            actor_type="operator",
            actor_id=actor_login,
            action="device_configuration_updated",
            entity_type="device",
            entity_id=str(device.id),
            details={"device_key": device.device_key, "changes": changes},
        )
        await session.commit()
        await session.refresh(device)

    location = await session.get(Location, device.location_id)
    assert location is not None
    return _to_device_read(device, location)
