from datetime import datetime, timedelta, timezone
from typing import Any
import uuid
from fastapi import HTTPException, status
from sqlalchemy import desc, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AuditLog,
    Device,
    DeviceEvent,
    Incident,
    IncidentEvent,
    Location,
    Notification,
    Operator,
    OperatorRole,
    Outbox,
    Rule,
)
from app.schemas.incidents import (
    IncidentAuditItem,
    IncidentDetailResponse,
    IncidentEvidenceEvent,
    IncidentListResponse,
    IncidentRead,
)
from app.services.audit_service import record_audit


def determine_default_assignee_team(
    *,
    event_type: str,
    severity: str,
    location_kind: str | None,
) -> str:
    """Route incidents to a responsible role/team based on context."""
    if event_type in {"compressor_failure", "power_failure"}:
        return "maintenance_technician"
    if event_type == "vehicle_route_deviation" or location_kind == "vehicle":
        return "fleet_dispatcher"
    if event_type == "temperature_reading" and severity == "critical":
        return "quality_compliance_officer"
    if event_type == "temperature_reading":
        return "warehouse_operator"
    if event_type in {"device_offline", "gateway_offline"}:
        return "system_administrator"
    return "operations_manager"


async def upsert_incident_for_rule_match(
    session: AsyncSession,
    *,
    device: Device,
    location: Location | None,
    rule: Rule,
    event: DeviceEvent,
    match_details: dict[str, Any] | None = None,
) -> tuple[Incident, bool]:
    """
    Create or update the single active incident for (device_id, rule_id).
    Returns (incident, created_new).
    """
    now = datetime.now(timezone.utc)
    default_team = determine_default_assignee_team(
        event_type=event.event_type,
        severity=rule.severity,
        location_kind=location.kind if location else None,
    )
    details_payload = {
        "rule_name": rule.name,
        "event_type": event.event_type,
        "last_payload": event.payload,
        **(match_details or {}),
    }

    # Check if an active incident already exists before upsert so we know whether to emit created vs updated
    existing_stmt = select(Incident.id).where(
        Incident.device_id == device.id,
        Incident.rule_id == rule.id,
        Incident.status.in_(["open", "acknowledged"]),
    )
    existed = (await session.execute(existing_stmt)).scalar_one_or_none() is not None

    upsert_stmt = (
        pg_insert(Incident)
        .values(
            id=uuid.uuid4(),
            device_id=device.id,
            rule_id=rule.id,
            rule_version=rule.version,
            title=f"{rule.name} ({device.device_key})",
            severity=rule.severity,
            status="open",
            assignee_team=default_team,
            triggered_at=now,
            updated_at=now,
            occurrence_count=1,
            latest_event_id=event.event_id,
            details=details_payload,
        )
        .on_conflict_do_update(
            index_elements=["device_id", "rule_id"],
            index_where=text("status IN ('open', 'acknowledged') AND rule_id IS NOT NULL"),
            set_={
                "occurrence_count": Incident.occurrence_count + 1,
                "latest_event_id": event.event_id,
                "updated_at": now,
                "details": details_payload,
            },
        )
        .returning(Incident)
    )
    incident = (await session.execute(upsert_stmt)).scalar_one()

    # Link event evidence idempotently
    link_stmt = (
        pg_insert(IncidentEvent)
        .values(
            id=uuid.uuid4(),
            incident_id=incident.id,
            event_id=event.event_id,
            linked_at=now,
        )
        .on_conflict_do_nothing(index_elements=["incident_id", "event_id"])
    )
    await session.execute(link_stmt)

    created_new = not existed
    if created_new:
        recipient_label = await _resolve_role_recipient(session, default_team)
        await record_audit(
            session,
            actor_type="system",
            actor_id="rule-engine",
            action="incident_created",
            entity_type="incident",
            entity_id=str(incident.id),
            details={
                "device_key": device.device_key,
                "rule_id": str(rule.id),
                "rule_version": rule.version,
                "severity": rule.severity,
                "assignee_team": default_team,
                "notified_recipient": recipient_label,
            },
        )
        session.add(
            Notification(
                id=uuid.uuid4(),
                incident_id=incident.id,
                action="incident_created",
                recipient=recipient_label,
                channel="in_app",
                status="pending",
                attempts=0,
                created_at=now,
            )
        )
        session.add(
            Outbox(
                id=uuid.uuid4(),
                message_key=f"incident.created:{incident.id}",
                topic="incident.created",
                payload={
                    "incident_id": str(incident.id),
                    "device_id": str(device.id),
                    "device_key": device.device_key,
                    "severity": incident.severity,
                    "status": incident.status,
                    "title": incident.title,
                    "assignee_team": incident.assignee_team,
                },
                status="pending",
                attempts=0,
                created_at=now,
            )
        )
    else:
        session.add(
            Outbox(
                id=uuid.uuid4(),
                message_key=f"incident.updated:{incident.id}:{event.event_id}",
                topic="incident.updated",
                payload={
                    "incident_id": str(incident.id),
                    "device_id": str(device.id),
                    "status": incident.status,
                    "occurrence_count": incident.occurrence_count,
                },
                status="pending",
                attempts=0,
                created_at=now,
            )
        )

    return incident, created_new


async def _resolve_role_recipient(session: AsyncSession, role_name: str) -> str:
    """Return 'role_name (Operator Name)' for clear notification routing visibility."""
    row = (
        await session.execute(
            select(Operator.display_name, Operator.login_identity)
            .join(OperatorRole, OperatorRole.operator_id == Operator.id)
            .where(OperatorRole.role_name == role_name, Operator.enabled.is_(True))
            .order_by(Operator.login_identity)
            .limit(1)
        )
    ).first()
    if row is None:
        return role_name
    display_name, login_identity = row
    return f"{role_name} ({display_name} / {login_identity})"


def _to_incident_read(inc: Incident, device_key: str | None, location_name: str | None) -> IncidentRead:
    return IncidentRead(
        id=inc.id,
        device_id=inc.device_id,
        device_key=device_key,
        location_name=location_name,
        rule_id=inc.rule_id,
        rule_version=inc.rule_version,
        title=inc.title,
        severity=inc.severity,
        status=inc.status,
        assignee_operator_id=inc.assignee_operator_id,
        assignee_team=inc.assignee_team,
        triggered_at=inc.triggered_at,
        updated_at=inc.updated_at,
        acknowledged_at=inc.acknowledged_at,
        acknowledged_by_id=inc.acknowledged_by_id,
        resolved_at=inc.resolved_at,
        resolved_by_id=inc.resolved_by_id,
        resolution_note=inc.resolution_note,
        occurrence_count=inc.occurrence_count,
        latest_event_id=inc.latest_event_id,
        details=inc.details,
    )


async def list_incidents(
    session: AsyncSession,
    *,
    status_filter: str | None = None,
    severity: str | None = None,
    device_id: uuid.UUID | None = None,
    assignee_team: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> IncidentListResponse:
    count_stmt = select(func.count()).select_from(Incident)
    stmt = (
        select(Incident, Device.device_key, Location.name)
        .join(Device, Incident.device_id == Device.id)
        .join(Location, Device.location_id == Location.id)
        .order_by(desc(Incident.updated_at))
        .limit(limit)
        .offset(offset)
    )
    if status_filter:
        count_stmt = count_stmt.where(Incident.status == status_filter)
        stmt = stmt.where(Incident.status == status_filter)
    if severity:
        count_stmt = count_stmt.where(Incident.severity == severity)
        stmt = stmt.where(Incident.severity == severity)
    if device_id is not None:
        count_stmt = count_stmt.where(Incident.device_id == device_id)
        stmt = stmt.where(Incident.device_id == device_id)
    if assignee_team:
        count_stmt = count_stmt.where(Incident.assignee_team == assignee_team)
        stmt = stmt.where(Incident.assignee_team == assignee_team)

    total = (await session.scalar(count_stmt)) or 0
    rows = (await session.execute(stmt)).all()
    items = [_to_incident_read(inc, dev_key, loc_name) for inc, dev_key, loc_name in rows]
    return IncidentListResponse(items=items, total=total)


async def get_incident_detail(session: AsyncSession, incident_id: uuid.UUID) -> IncidentDetailResponse | None:
    row = (
        await session.execute(
            select(Incident, Device.device_key, Location.name)
            .join(Device, Incident.device_id == Device.id)
            .join(Location, Device.location_id == Location.id)
            .where(Incident.id == incident_id)
        )
    ).first()
    if row is None:
        return None
    inc, dev_key, loc_name = row

    events = (
        await session.execute(
            select(DeviceEvent)
            .join(IncidentEvent, IncidentEvent.event_id == DeviceEvent.event_id)
            .where(IncidentEvent.incident_id == incident_id)
            .order_by(desc(DeviceEvent.received_at))
            .limit(30)
        )
    ).scalars().all()

    audits = (
        await session.execute(
            select(AuditLog)
            .where(AuditLog.entity_type == "incident", AuditLog.entity_id == str(incident_id))
            .order_by(desc(AuditLog.occurred_at))
        )
    ).scalars().all()

    base = _to_incident_read(inc, dev_key, loc_name)
    return IncidentDetailResponse(
        **base.model_dump(),
        evidence_events=[
            IncidentEvidenceEvent(
                id=ev.id,
                event_id=ev.event_id,
                event_type=ev.event_type,
                event_timestamp=ev.event_timestamp,
                received_at=ev.received_at,
                payload=ev.payload,
            )
            for ev in events
        ],
        audit_logs=[
            IncidentAuditItem(
                id=a.id,
                actor_type=a.actor_type,
                actor_id=a.actor_id,
                action=a.action,
                occurred_at=a.occurred_at,
                details=a.details,
            )
            for a in audits
        ],
    )


def _ensure_can_act_on_incident(operator: Operator, inc: Incident) -> None:
    """Enforce RBAC: managers/admins or the assigned role/operator may acknowledge/resolve."""
    op_roles = {r.role_name for r in operator.roles}
    if op_roles.intersection({"operations_manager", "system_administrator"}):
        return
    if inc.assignee_operator_id == operator.id:
        return
    if inc.assignee_team and inc.assignee_team in op_roles:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Role {sorted(op_roles)} cannot act on incident assigned to '{inc.assignee_team}'",
    )


async def acknowledge_incident(
    session: AsyncSession,
    incident_id: uuid.UUID,
    operator: Operator,
) -> IncidentRead:
    inc = await session.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")
    _ensure_can_act_on_incident(operator, inc)
    if inc.status == "resolved":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot acknowledge a resolved incident")
    if inc.status == "acknowledged":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Incident is already acknowledged")

    now = datetime.now(timezone.utc)
    inc.status = "acknowledged"
    inc.acknowledged_at = now
    inc.acknowledged_by_id = operator.id
    inc.updated_at = now

    await record_audit(
        session,
        actor_type="operator",
        actor_id=operator.login_identity,
        action="incident_acknowledged",
        entity_type="incident",
        entity_id=str(inc.id),
        details={"operator_id": str(operator.id)},
    )
    session.add(
        Outbox(
            id=uuid.uuid4(),
            message_key=f"incident.acknowledged:{inc.id}:{now.isoformat()}",
            topic="incident.updated",
            payload={"incident_id": str(inc.id), "status": inc.status, "device_id": str(inc.device_id)},
            status="pending",
            attempts=0,
            created_at=now,
        )
    )
    await session.commit()
    detail = await get_incident_detail(session, incident_id)
    assert detail is not None
    return IncidentRead.model_validate(detail.model_dump())


async def resolve_incident(
    session: AsyncSession,
    incident_id: uuid.UUID,
    operator: Operator,
    resolution_note: str | None = None,
) -> IncidentRead:
    inc = await session.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")
    _ensure_can_act_on_incident(operator, inc)
    if inc.status == "resolved":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Incident is already resolved")

    now = datetime.now(timezone.utc)
    inc.status = "resolved"
    inc.resolved_at = now
    inc.resolved_by_id = operator.id
    inc.resolution_note = resolution_note
    inc.updated_at = now

    await record_audit(
        session,
        actor_type="operator",
        actor_id=operator.login_identity,
        action="incident_resolved",
        entity_type="incident",
        entity_id=str(inc.id),
        details={"operator_id": str(operator.id), "resolution_note": resolution_note},
    )
    session.add(
        Outbox(
            id=uuid.uuid4(),
            message_key=f"incident.resolved:{inc.id}:{now.isoformat()}",
            topic="incident.updated",
            payload={"incident_id": str(inc.id), "status": inc.status, "device_id": str(inc.device_id)},
            status="pending",
            attempts=0,
            created_at=now,
        )
    )
    await session.commit()
    detail = await get_incident_detail(session, incident_id)
    assert detail is not None
    return IncidentRead.model_validate(detail.model_dump())


async def assign_incident(
    session: AsyncSession,
    incident_id: uuid.UUID,
    operator: Operator,
    *,
    assignee_operator_id: uuid.UUID | None = None,
    assignee_team: str | None = None,
) -> IncidentRead:
    inc = await session.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")
    if assignee_operator_id is not None:
        target = await session.get(Operator, assignee_operator_id)
        if target is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignee operator not found")

    now = datetime.now(timezone.utc)
    inc.assignee_operator_id = assignee_operator_id
    if assignee_team is not None:
        inc.assignee_team = assignee_team
    inc.updated_at = now

    await record_audit(
        session,
        actor_type="operator",
        actor_id=operator.login_identity,
        action="incident_assigned",
        entity_type="incident",
        entity_id=str(inc.id),
        details={
            "assignee_operator_id": str(assignee_operator_id) if assignee_operator_id else None,
            "assignee_team": inc.assignee_team,
        },
    )
    session.add(
        Outbox(
            id=uuid.uuid4(),
            message_key=f"incident.assigned:{inc.id}:{now.isoformat()}",
            topic="incident.assigned",
            payload={
                "incident_id": str(inc.id),
                "assignee_operator_id": str(assignee_operator_id) if assignee_operator_id else None,
                "assignee_team": inc.assignee_team,
            },
            status="pending",
            attempts=0,
            created_at=now,
        )
    )
    await session.commit()
    detail = await get_incident_detail(session, incident_id)
    assert detail is not None
    return IncidentRead.model_validate(detail.model_dump())


async def escalate_overdue_critical_incidents(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    escalation_minutes: int = 5,
) -> int:
    """Escalate unacknowledged critical incidents older than 5 minutes to Operations Manager."""
    current = now or datetime.now(timezone.utc)
    cutoff = current - timedelta(minutes=escalation_minutes)

    stmt = select(Incident).where(
        Incident.status == "open",
        Incident.severity == "critical",
        Incident.triggered_at <= cutoff,
    )
    candidates = (await session.execute(stmt)).scalars().all()
    escalated_count = 0

    for inc in candidates:
        if inc.details.get("escalated") is True:
            continue
        inc.assignee_team = "operations_manager"
        inc.updated_at = current
        inc.details = {**inc.details, "escalated": True, "escalated_at": current.isoformat()}

        await record_audit(
            session,
            actor_type="system",
            actor_id="escalation-monitor",
            action="incident_escalated",
            entity_type="incident",
            entity_id=str(inc.id),
            details={"reason": f"Unacknowledged critical incident > {escalation_minutes} minutes"},
        )
        session.add(
            Notification(
                id=uuid.uuid4(),
                incident_id=inc.id,
                action="incident_escalated",
                recipient="operations_manager",
                channel="in_app",
                status="pending",
                attempts=0,
                created_at=current,
            )
        )
        session.add(
            Outbox(
                id=uuid.uuid4(),
                message_key=f"incident.escalated:{inc.id}",
                topic="incident.escalated",
                payload={"incident_id": str(inc.id), "assignee_team": "operations_manager"},
                status="pending",
                attempts=0,
                created_at=current,
            )
        )
        escalated_count += 1

    if escalated_count > 0:
        await session.commit()
    return escalated_count
