from datetime import datetime, timedelta, timezone
import uuid
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Device, DeviceEvent, Incident, Location, Outbox, Rule
from app.services.audit_service import record_audit
from app.services.rule_engine import evaluate_rules_for_event


async def record_device_heartbeat(
    session: AsyncSession,
    device: Device,
    *,
    now: datetime | None = None,
) -> dict:
    """
    Record an authenticated current liveness heartbeat for a device.
    Transitions offline -> online and resolves active offline incidents.
    """
    current = now or datetime.now(timezone.utc)
    was_offline = device.status == "offline"

    device.status = "online"
    device.last_seen_at = current
    device.updated_at = current

    if was_offline:
        await record_audit(
            session,
            actor_type="device",
            actor_id=device.device_key,
            action="device_reconnected",
            entity_type="device",
            entity_id=str(device.id),
            details={"device_key": device.device_key, "reconnected_at": current.isoformat()},
        )
        session.add(
            Outbox(
                id=uuid.uuid4(),
                message_key=f"device.status_changed:{device.id}:online:{current.isoformat()}",
                topic="device.status_changed",
                payload={
                    "device_id": str(device.id),
                    "device_key": device.device_key,
                    "status": "online",
                    "last_seen_at": current.isoformat(),
                },
                status="pending",
                attempts=0,
                created_at=current,
            )
        )

        # Auto-resolve active offline incidents for this device on fresh reconnect
        offline_rule_ids = (
            await session.execute(
                select(Rule.id).where(Rule.event_type.in_(["device_offline", "gateway_offline"]))
            )
        ).scalars().all()
        if offline_rule_ids:
            active_offline_incidents = (
                await session.execute(
                    select(Incident).where(
                        Incident.device_id == device.id,
                        Incident.rule_id.in_(offline_rule_ids),
                        Incident.status.in_(["open", "acknowledged"]),
                    )
                )
            ).scalars().all()
            for inc in active_offline_incidents:
                inc.status = "resolved"
                inc.resolved_at = current
                inc.resolution_note = "Device reconnected via authenticated heartbeat"
                inc.updated_at = current
                await record_audit(
                    session,
                    actor_type="system",
                    actor_id="health-monitor",
                    action="incident_resolved",
                    entity_type="incident",
                    entity_id=str(inc.id),
                    details={"reason": "device_reconnected"},
                )

    await session.commit()
    return {
        "device_key": device.device_key,
        "status": device.status,
        "last_seen_at": current.isoformat(),
        "reconnected": was_offline,
    }


async def scan_offline_devices(
    session: AsyncSession,
    *,
    now: datetime | None = None,
) -> list[str]:
    """
    Detect online devices whose last_seen_at is older than expected_interval_seconds.
    Performs an idempotent guarded transition online -> offline and triggers offline rules.
    """
    current = now or datetime.now(timezone.utc)
    candidates = (
        await session.execute(
            select(Device).where(
                Device.status == "online",
                Device.last_seen_at.is_not(None),
            )
        )
    ).scalars().all()

    transitioned_keys: list[str] = []
    for dev in candidates:
        assert dev.last_seen_at is not None
        cutoff = current - timedelta(seconds=dev.expected_interval_seconds)
        if dev.last_seen_at > cutoff:
            continue

        # Guarded atomic transition online -> offline
        res = await session.execute(
            update(Device)
            .where(Device.id == dev.id, Device.status == "online")
            .values(status="offline", updated_at=current)
            .returning(Device.id)
        )
        if res.scalar_one_or_none() is None:
            continue

        transitioned_keys.append(dev.device_key)
        event_type = "gateway_offline" if dev.category == "gateway" else "device_offline"
        platform_event_id = uuid.uuid4()
        platform_event = DeviceEvent(
            id=uuid.uuid4(),
            event_id=platform_event_id,
            device_id=dev.id,
            event_type=event_type,
            event_timestamp=current,
            received_at=current,
            payload={
                "last_seen_at": dev.last_seen_at.isoformat(),
                "expected_interval_seconds": dev.expected_interval_seconds,
            },
            processing_metadata={"source": "health-monitor"},
        )
        session.add(platform_event)
        await session.flush()

        location = await session.get(Location, dev.location_id)
        await evaluate_rules_for_event(
            session,
            device=dev,
            location=location,
            event=platform_event,
        )

        await record_audit(
            session,
            actor_type="system",
            actor_id="health-monitor",
            action="device_offline",
            entity_type="device",
            entity_id=str(dev.id),
            details={"device_key": dev.device_key, "last_seen_at": dev.last_seen_at.isoformat()},
        )
        session.add(
            Outbox(
                id=uuid.uuid4(),
                message_key=f"device.status_changed:{dev.id}:offline:{current.isoformat()}",
                topic="device.status_changed",
                payload={
                    "device_id": str(dev.id),
                    "device_key": dev.device_key,
                    "status": "offline",
                    "last_seen_at": dev.last_seen_at.isoformat(),
                },
                status="pending",
                attempts=0,
                created_at=current,
            )
        )

    if transitioned_keys:
        await session.commit()
    return transitioned_keys
