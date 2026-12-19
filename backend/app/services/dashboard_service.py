from datetime import datetime, timezone
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.redis_streams import get_stream_metrics
from app.models import Device, DeviceEvent, Incident, Location, Notification, Operator, Rule
from app.services.incident_service import list_incidents
from app.services.notification_service import list_notifications

ROLE_DESCRIPTIONS: dict[str, dict] = {
    "operations_manager": {
        "scope": "All warehouses, vehicles, critical escalations, and incident assignment",
        "permissions": ["View all incidents", "Acknowledge/Resolve any incident", "Assign incidents", "Create/Edit/Disable rules"],
    },
    "system_administrator": {
        "scope": "System-wide fleet, device registration/credentials, offline/gateway health",
        "permissions": ["Register & edit devices", "View all incidents", "Acknowledge/Resolve any incident", "Create/Edit/Disable rules"],
    },
    "warehouse_operator": {
        "scope": "Warehouse storage conditions, door & refrigeration alerts",
        "permissions": ["View warehouse_operator queue", "Acknowledge/Resolve warehouse_operator incidents"],
    },
    "fleet_dispatcher": {
        "scope": "Refrigerated trucks, GPS & route deviation alerts",
        "permissions": ["View fleet_dispatcher queue", "Acknowledge/Resolve fleet_dispatcher incidents", "Assign fleet incidents"],
    },
    "maintenance_technician": {
        "scope": "Compressor, refrigeration, and electrical/power failures",
        "permissions": ["View maintenance_technician queue", "Acknowledge/Resolve maintenance_technician incidents"],
    },
    "quality_compliance_officer": {
        "scope": "Critical temperature excursions and compliance evidence",
        "permissions": ["View quality_compliance_officer queue", "Acknowledge/Resolve critical excursion incidents"],
    },
}


async def get_dashboard_snapshot(
    session: AsyncSession,
    *,
    operator: Operator | None = None,
    scope: str = "role",
) -> dict:
    """Return authoritative operational snapshot, scoped by operator role when applicable."""
    op_roles = sorted(r.role_name for r in operator.roles) if operator else []
    is_global_role = any(r in {"operations_manager", "system_administrator"} for r in op_roles)
    primary_role = op_roles[0] if op_roles else "operations_manager"
    filter_team = None if (not operator or is_global_role or scope == "all") else primary_role

    online_devices = (
        await session.scalar(select(func.count()).select_from(Device).where(Device.status == "online"))
    ) or 0
    offline_devices = (
        await session.scalar(select(func.count()).select_from(Device).where(Device.status == "offline"))
    ) or 0
    open_inc_stmt = select(func.count()).select_from(Incident).where(Incident.status == "open")
    ack_inc_stmt = select(func.count()).select_from(Incident).where(Incident.status == "acknowledged")
    crit_inc_stmt = (
        select(func.count())
        .select_from(Incident)
        .where(Incident.status.in_(["open", "acknowledged"]), Incident.severity == "critical")
    )
    if filter_team:
        open_inc_stmt = open_inc_stmt.where(Incident.assignee_team == filter_team)
        ack_inc_stmt = ack_inc_stmt.where(Incident.assignee_team == filter_team)
        crit_inc_stmt = crit_inc_stmt.where(Incident.assignee_team == filter_team)

    open_incidents = (await session.scalar(open_inc_stmt)) or 0
    ack_incidents = (await session.scalar(ack_inc_stmt)) or 0
    critical_active = (await session.scalar(crit_inc_stmt)) or 0
    enabled_rules = (
        await session.scalar(select(func.count()).select_from(Rule).where(Rule.enabled.is_(True)))
    ) or 0
    total_events = (await session.scalar(select(func.count()).select_from(DeviceEvent))) or 0

    recent_events_rows = (
        await session.execute(
            select(DeviceEvent, Device.device_key, Location.name)
            .join(Device, DeviceEvent.device_id == Device.id)
            .join(Location, Device.location_id == Location.id)
            .order_by(desc(DeviceEvent.received_at))
            .limit(20)
        )
    ).all()

    recent_events = [
        {
            "id": str(ev.id),
            "event_id": str(ev.event_id),
            "device_key": dev_key,
            "location_name": loc_name,
            "event_type": ev.event_type,
            "event_timestamp": ev.event_timestamp.isoformat(),
            "received_at": ev.received_at.isoformat(),
            "sequence_number": ev.sequence_number,
            "payload": ev.payload,
        }
        for ev, dev_key, loc_name in recent_events_rows
    ]

    incidents_resp = await list_incidents(
        session,
        assignee_team=filter_team,
        limit=25,
        offset=0,
    )
    all_notifications = await list_notifications(session, limit=40)
    if filter_team:
        notifications = [n for n in all_notifications if n["recipient"].startswith(filter_team)]
    else:
        notifications = all_notifications

    try:
        queue = await get_stream_metrics()
    except Exception:  # noqa: BLE001
        queue = {"stream_length": 0, "pending_count": 0, "dlq_length": 0}

    role_meta = ROLE_DESCRIPTIONS.get(
        primary_role,
        {"scope": "Operations", "permissions": []},
    )

    return {
        "snapshot_at": datetime.now(timezone.utc).isoformat(),
        "role_context": {
            "login_identity": operator.login_identity if operator else "anonymous",
            "display_name": operator.display_name if operator else "Anonymous",
            "roles": op_roles,
            "primary_role": primary_role,
            "is_global_scope": is_global_role or scope == "all",
            "filtered_team": filter_team,
            "scope_description": role_meta["scope"],
            "permissions": role_meta["permissions"],
        },
        "summary": {
            "online_devices": online_devices,
            "offline_devices": offline_devices,
            "open_incidents": open_incidents,
            "acknowledged_incidents": ack_incidents,
            "critical_active_incidents": critical_active,
            "enabled_rules": enabled_rules,
            "total_events": total_events,
        },
        "queue": queue,
        "recent_incidents": [item.model_dump(mode="json") for item in incidents_resp.items],
        "recent_events": recent_events,
        "recent_notifications": notifications,
    }
