from datetime import datetime, timedelta, timezone
from typing import Any
import uuid
from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Device, DeviceEvent, DeviceRuleState, Location, Rule
from app.services.incident_service import upsert_incident_for_rule_match


def _compare(actual: Any, op: str, expected: Any) -> bool:
    if actual is None:
        return False
    try:
        if op == "gt":
            return float(actual) > float(expected)
        if op == "lt":
            return float(actual) < float(expected)
        if op == "gte":
            return float(actual) >= float(expected)
        if op == "lte":
            return float(actual) <= float(expected)
        if op == "eq":
            return actual == expected
        if op == "ne":
            return actual != expected
    except (TypeError, ValueError):
        return False
    return False


def _resolve_field(field: str, event: DeviceEvent, device: Device, location: Location | None) -> Any:
    if field in event.payload:
        return event.payload[field]
    if field == "location_id":
        return str(device.location_id)
    if field == "location_slug" and location is not None:
        return location.metadata_.get("slug")
    if field == "device_category":
        return device.category
    if field == "device_key":
        return device.device_key
    return None


def _evaluate_leaf_stateless(
    cond: dict[str, Any],
    event: DeviceEvent,
    device: Device,
    location: Location | None,
) -> bool:
    cond_type = cond.get("type", "threshold")
    if cond_type == "event_match":
        return True
    if cond_type == "threshold":
        actual = _resolve_field(str(cond.get("field", "")), event, device, location)
        return _compare(actual, str(cond.get("operator", "")), cond.get("value"))
    if cond_type == "range_outside":
        actual = _resolve_field(str(cond.get("field", "")), event, device, location)
        if actual is None:
            return False
        try:
            val = float(actual)
            return val < float(cond["min"]) or val > float(cond["max"])
        except (TypeError, ValueError):
            return False
    return False


def evaluate_stateless_condition(
    cond: dict[str, Any],
    event: DeviceEvent,
    device: Device,
    location: Location | None,
) -> bool:
    """Evaluate a stateless condition or AND/OR group using allowlisted operators."""
    if "conditions" in cond:
        group_op = str(cond.get("operator", "AND")).upper()
        results = [
            evaluate_stateless_condition(sub, event, device, location)
            for sub in cond["conditions"]
        ]
        return all(results) if group_op == "AND" else any(results)
    return _evaluate_leaf_stateless(cond, event, device, location)


def _rule_matches_scope(rule: Rule, device: Device, location: Location | None) -> bool:
    if rule.location_id is not None and rule.location_id != device.location_id:
        return False
    if rule.device_category and rule.device_category != device.category:
        return False
    scope = rule.scope or {}
    if scope.get("device_key") and scope["device_key"] != device.device_key:
        return False
    if scope.get("location_id") and str(scope["location_id"]) != str(device.location_id):
        return False
    if scope.get("device_category") and scope["device_category"] != device.category:
        return False
    if scope.get("location_kind") and (location is None or scope["location_kind"] != location.kind):
        return False
    return True


async def _get_rule_state(
    session: AsyncSession, device_id: uuid.UUID, rule_id: uuid.UUID
) -> DeviceRuleState | None:
    return (
        await session.execute(
            select(DeviceRuleState).where(
                DeviceRuleState.device_id == device_id,
                DeviceRuleState.rule_id == rule_id,
            )
        )
    ).scalar_one_or_none()


async def _upsert_rule_state(
    session: AsyncSession,
    *,
    device_id: uuid.UUID,
    rule_id: uuid.UUID,
    state: dict[str, Any],
    started_at: datetime,
) -> None:
    now = datetime.now(timezone.utc)
    stmt = (
        pg_insert(DeviceRuleState)
        .values(
            id=uuid.uuid4(),
            device_id=device_id,
            rule_id=rule_id,
            state=state,
            started_at=started_at,
            updated_at=now,
        )
        .on_conflict_do_update(
            index_elements=["device_id", "rule_id"],
            set_={"state": state, "started_at": started_at, "updated_at": now},
        )
    )
    await session.execute(stmt)


async def _clear_rule_state(session: AsyncSession, device_id: uuid.UUID, rule_id: uuid.UUID) -> None:
    await session.execute(
        delete(DeviceRuleState).where(
            DeviceRuleState.device_id == device_id,
            DeviceRuleState.rule_id == rule_id,
        )
    )


async def _evaluate_stateful_rule(
    session: AsyncSession,
    rule: Rule,
    device: Device,
    location: Location | None,
    event: DeviceEvent,
) -> tuple[bool, dict[str, Any]]:
    """Evaluate duration, sustained_threshold, or rolling_count conditions."""
    cond = rule.condition
    cond_type = cond.get("type")
    ev_time = event.event_timestamp

    if cond_type == "duration":
        open_ev = cond.get("state_open_event", rule.event_type)
        close_ev = cond.get("state_close_event")
        duration_sec = int(cond.get("duration_seconds", 300))

        if close_ev and event.event_type == close_ev:
            await _clear_rule_state(session, device.id, rule.id)
            return False, {}

        if event.event_type == open_ev:
            existing = await _get_rule_state(session, device.id, rule.id)
            started_at = existing.started_at if existing else ev_time
            if ev_time < started_at:
                started_at = ev_time
            elapsed = (ev_time - started_at).total_seconds()
            await _upsert_rule_state(
                session,
                device_id=device.id,
                rule_id=rule.id,
                state={"open": True, "started_at": started_at.isoformat()},
                started_at=started_at,
            )
            if elapsed >= duration_sec:
                return True, {"elapsed_seconds": elapsed, "duration_seconds": duration_sec}
        return False, {}

    if cond_type == "sustained_threshold":
        duration_sec = int(cond.get("duration_seconds", 300))
        actual = _resolve_field(str(cond.get("field", "")), event, device, location)
        matched = _compare(actual, str(cond.get("operator", "")), cond.get("value"))
        if not matched:
            await _clear_rule_state(session, device.id, rule.id)
            return False, {}

        existing = await _get_rule_state(session, device.id, rule.id)
        started_at = existing.started_at if existing else ev_time
        if ev_time < started_at:
            started_at = ev_time
        elapsed = (ev_time - started_at).total_seconds()
        await _upsert_rule_state(
            session,
            device_id=device.id,
            rule_id=rule.id,
            state={"active": True, "started_at": started_at.isoformat()},
            started_at=started_at,
        )
        if elapsed >= duration_sec:
            return True, {"elapsed_seconds": elapsed, "duration_seconds": duration_sec}
        return False, {}

    if cond_type == "rolling_count":
        window_sec = int(cond.get("window_seconds", 600))
        target_count = int(cond.get("count", 3))
        actual = _resolve_field(str(cond.get("field", "")), event, device, location)
        matched = _compare(actual, str(cond.get("operator", "")), cond.get("value"))
        if not matched:
            return False, {}

        existing = await _get_rule_state(session, device.id, rule.id)
        prev_timestamps: list[str] = list((existing.state or {}).get("timestamps", [])) if existing else []
        cutoff = ev_time - timedelta(seconds=window_sec)
        kept = [
            ts
            for ts in prev_timestamps
            if datetime.fromisoformat(ts) >= cutoff
        ]
        kept.append(ev_time.isoformat())
        await _upsert_rule_state(
            session,
            device_id=device.id,
            rule_id=rule.id,
            state={"timestamps": kept},
            started_at=datetime.fromisoformat(kept[0]),
        )
        if len(kept) >= target_count:
            return True, {"window_count": len(kept), "threshold_count": target_count}
        return False, {}

    return False, {}


async def evaluate_rules_for_event(
    session: AsyncSession,
    *,
    device: Device,
    location: Location | None,
    event: DeviceEvent,
) -> list[uuid.UUID]:
    """
    Retrieve enabled rules matching event_type (or duration close event) and scope,
    evaluate each rule independently, and upsert incidents on match.
    """
    stmt = select(Rule).where(
        Rule.enabled.is_(True),
        or_(
            Rule.event_type == event.event_type,
            Rule.condition["state_close_event"].astext == event.event_type,
        ),
    )
    rules = (await session.execute(stmt)).scalars().all()
    triggered_incident_ids: list[uuid.UUID] = []

    for rule in rules:
        if not _rule_matches_scope(rule, device, location):
            continue

        cond_type = rule.condition.get("type", "threshold")
        if cond_type in {"duration", "sustained_threshold", "rolling_count"}:
            matched, details = await _evaluate_stateful_rule(session, rule, device, location, event)
        else:
            matched = evaluate_stateless_condition(rule.condition, event, device, location)
            details = {"condition": rule.condition} if matched else {}

        if matched:
            incident, _created = await upsert_incident_for_rule_match(
                session,
                device=device,
                location=location,
                rule=rule,
                event=event,
                match_details=details,
            )
            triggered_incident_ids.append(incident.id)

    return triggered_incident_ids
