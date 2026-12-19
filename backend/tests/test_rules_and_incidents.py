import os
import uuid
from datetime import datetime, timedelta, timezone
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.infrastructure.database import get_db
from app.main import app
from app.models import (
    AuditLog,
    Device,
    DeviceEvent,
    DeviceRuleState,
    Incident,
    IncidentEvent,
    Location,
    Notification,
    Outbox,
    Rule,
)
from app.seed import seed_all
from app.services.event_processor import process_stream_envelope
from app.services.incident_service import escalate_overdue_critical_incidents

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://frostwatch:frostwatch_dev_password@localhost:5433/frostwatch",
)


@pytest_asyncio.fixture
async def test_env():
    engine = create_async_engine(TEST_DB_URL, future=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        await seed_all(session)
        # Ensure clean slate for incidents and rule state before test
        await session.execute(delete(Notification))
        await session.execute(delete(IncidentEvent))
        await session.execute(delete(Incident))
        await session.execute(delete(DeviceRuleState))
        await session.commit()

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    created_event_ids: list[uuid.UUID] = []
    created_rule_ids: list[uuid.UUID] = []

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac, session_factory, created_event_ids, created_rule_ids

    # Cleanup test artifacts
    async with session_factory() as session:
        if created_event_ids:
            inc_ids = (
                await session.execute(
                    select(IncidentEvent.incident_id).where(IncidentEvent.event_id.in_(created_event_ids))
                )
            ).scalars().all()
            if inc_ids:
                await session.execute(delete(Notification).where(Notification.incident_id.in_(inc_ids)))
                await session.execute(delete(IncidentEvent).where(IncidentEvent.incident_id.in_(inc_ids)))
                await session.execute(delete(Incident).where(Incident.id.in_(inc_ids)))
                await session.execute(
                    delete(AuditLog).where(
                        AuditLog.entity_type == "incident",
                        AuditLog.entity_id.in_([str(i) for i in inc_ids]),
                    )
                )
            await session.execute(delete(DeviceEvent).where(DeviceEvent.event_id.in_(created_event_ids)))
            await session.execute(
                delete(Outbox).where(Outbox.message_key.in_([f"event.processed:{e}" for e in created_event_ids]))
            )
        if created_rule_ids:
            await session.execute(delete(DeviceRuleState).where(DeviceRuleState.rule_id.in_(created_rule_ids)))
            await session.execute(delete(Rule).where(Rule.id.in_(created_rule_ids)))
        await session.commit()

    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_rules_crud_and_validation(test_env) -> None:
    client, _sf, _eids, created_rule_ids = test_env

    # List 12 seeded rules
    list_res = await client.get("/api/v1/rules")
    assert list_res.status_code == 200
    assert len(list_res.json()) >= 12

    # Unsupported operator -> 422
    bad = await client.post(
        "/api/v1/rules",
        json={
            "name": f"Bad Rule {uuid.uuid4().hex[:6]}",
            "event_type": "temperature_reading",
            "condition": {"type": "threshold", "field": "temperature", "operator": "eval", "value": 5},
            "severity": "major",
        },
        headers={"X-Operator-Login": "ops.manager"},
    )
    assert bad.status_code == 422

    # Unauthorized role -> 403
    forbidden = await client.post(
        "/api/v1/rules",
        json={
            "name": f"Forbidden Rule {uuid.uuid4().hex[:6]}",
            "event_type": "temperature_reading",
            "condition": {"type": "threshold", "field": "temperature", "operator": "gt", "value": 5},
            "severity": "major",
        },
        headers={"X-Operator-Login": "wh.op1"},
    )
    assert forbidden.status_code == 403

    # Create valid custom AND rule
    rule_name = f"Custom Temp Rule {uuid.uuid4().hex[:6]}"
    created = await client.post(
        "/api/v1/rules",
        json={
            "name": rule_name,
            "event_type": "temperature_reading",
            "condition": {
                "operator": "AND",
                "conditions": [
                    {"type": "threshold", "field": "temperature", "operator": "gt", "value": 9.0},
                    {"type": "threshold", "field": "device_category", "operator": "eq", "value": "temperature_sensor"},
                ],
            },
            "severity": "critical",
        },
        headers={"X-Operator-Login": "ops.manager"},
    )
    assert created.status_code == 201
    rule = created.json()
    created_rule_ids.append(uuid.UUID(rule["id"]))
    assert rule["version"] == 1
    assert rule["is_system"] is False

    # Update increments version
    patched = await client.patch(
        f"/api/v1/rules/{rule['id']}",
        json={"severity": "major"},
        headers={"X-Operator-Login": "ops.manager"},
    )
    assert patched.status_code == 200
    assert patched.json()["version"] == 2

    # Delete soft-disables
    disabled = await client.delete(
        f"/api/v1/rules/{rule['id']}",
        headers={"X-Operator-Login": "ops.manager"},
    )
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False


@pytest.mark.asyncio
async def test_rule_evaluation_deduplication_lifecycle_and_escalation(test_env) -> None:
    client, session_factory, created_event_ids, _rids = test_env

    async with session_factory() as session:
        device = (await session.execute(select(Device).where(Device.device_key == "TEMP-101"))).scalar_one()

    now = datetime.now(timezone.utc)
    e1 = uuid.uuid4()
    e2 = uuid.uuid4()
    created_event_ids.extend([e1, e2])

    async with session_factory() as session:
        await process_stream_envelope(
            session,
            {
                "event_id": str(e1),
                "device_id": str(device.id),
                "device_key": device.device_key,
                "event_type": "temperature_reading",
                "event_timestamp": now.isoformat(),
                "received_at": now.isoformat(),
                "payload": {"temperature": 10.5, "unit": "celsius"},
            },
            stream_id="1-0",
        )
        await process_stream_envelope(
            session,
            {
                "event_id": str(e2),
                "device_id": str(device.id),
                "device_key": device.device_key,
                "event_type": "temperature_reading",
                "event_timestamp": (now + timedelta(seconds=10)).isoformat(),
                "received_at": (now + timedelta(seconds=10)).isoformat(),
                "payload": {"temperature": 11.2, "unit": "celsius"},
            },
            stream_id="2-0",
        )

    # Should have created ONE active incident with occurrence_count == 2
    inc_res = await client.get("/api/v1/incidents", params={"device_id": str(device.id), "status": "open"})
    assert inc_res.status_code == 200
    items = inc_res.json()["items"]
    assert len(items) == 1
    inc = items[0]
    assert inc["occurrence_count"] == 2
    assert inc["severity"] == "critical"
    assert inc["assignee_team"] == "quality_compliance_officer"

    # Detail shows 2 linked evidence events
    detail = (await client.get(f"/api/v1/incidents/{inc['id']}")).json()
    assert len(detail["evidence_events"]) == 2

    # Escalate overdue critical incident using simulated future clock (+6 minutes)
    async with session_factory() as session:
        escalated = await escalate_overdue_critical_incidents(
            session,
            now=now + timedelta(minutes=6),
            escalation_minutes=5,
        )
        assert escalated >= 1

    detail_after_esc = (await client.get(f"/api/v1/incidents/{inc['id']}")).json()
    assert detail_after_esc["assignee_team"] == "operations_manager"
    assert detail_after_esc["details"]["escalated"] is True

    # Acknowledge -> Resolve -> 409 on re-acknowledge
    ack_res = await client.post(
        f"/api/v1/incidents/{inc['id']}/acknowledge",
        headers={"X-Operator-Login": "ops.manager"},
    )
    assert ack_res.status_code == 200
    assert ack_res.json()["status"] == "acknowledged"

    res_res = await client.post(
        f"/api/v1/incidents/{inc['id']}/resolve",
        json={"resolution_note": "Cooling restored"},
        headers={"X-Operator-Login": "ops.manager"},
    )
    assert res_res.status_code == 200
    assert res_res.json()["status"] == "resolved"

    re_ack = await client.post(
        f"/api/v1/incidents/{inc['id']}/acknowledge",
        headers={"X-Operator-Login": "ops.manager"},
    )
    assert re_ack.status_code == 409


@pytest.mark.asyncio
async def test_stateful_duration_and_rolling_count_rules(test_env) -> None:
    client, session_factory, created_event_ids, _rids = test_env

    async with session_factory() as session:
        door = (await session.execute(select(Device).where(Device.device_key == "DOOR-301"))).scalar_one()
        temp = (await session.execute(select(Device).where(Device.device_key == "TEMP-102"))).scalar_one()

    base = datetime.now(timezone.utc)
    d1, d2 = uuid.uuid4(), uuid.uuid4()
    created_event_ids.extend([d1, d2])

    # Door opened at t=0 and still open at t=310s -> triggers 5-min door rule
    async with session_factory() as session:
        await process_stream_envelope(
            session,
            {
                "event_id": str(d1),
                "device_id": str(door.id),
                "device_key": door.device_key,
                "event_type": "cargo_door_opened",
                "event_timestamp": base.isoformat(),
                "received_at": base.isoformat(),
                "payload": {"door_id": "BAY-1", "is_open": True},
            },
            stream_id="10-0",
        )
        await process_stream_envelope(
            session,
            {
                "event_id": str(d2),
                "device_id": str(door.id),
                "device_key": door.device_key,
                "event_type": "cargo_door_opened",
                "event_timestamp": (base + timedelta(seconds=310)).isoformat(),
                "received_at": (base + timedelta(seconds=310)).isoformat(),
                "payload": {"door_id": "BAY-1", "is_open": True},
            },
            stream_id="11-0",
        )

    door_inc = (await client.get("/api/v1/incidents", params={"device_id": str(door.id)})).json()["items"]
    assert len(door_inc) == 1
    assert "Cargo door open" in door_inc[0]["title"]

    # Clean up door rule state and incident before ending
    async with session_factory() as session:
        await session.execute(delete(DeviceRuleState).where(DeviceRuleState.device_id == door.id))
        await session.commit()

    # Rolling count (3 readings > 8.0 within 600s) on TEMP-102
    r_ids = [uuid.uuid4(), uuid.uuid4(), uuid.uuid4()]
    created_event_ids.extend(r_ids)
    async with session_factory() as session:
        for idx, eid in enumerate(r_ids):
            ts = base + timedelta(seconds=idx * 30)
            await process_stream_envelope(
                session,
                {
                    "event_id": str(eid),
                    "device_id": str(temp.id),
                    "device_key": temp.device_key,
                    "event_type": "temperature_reading",
                    "event_timestamp": ts.isoformat(),
                    "received_at": ts.isoformat(),
                    "payload": {"temperature": 9.5},
                },
                stream_id=f"2{idx}-0",
            )

    temp_incs = (await client.get("/api/v1/incidents", params={"device_id": str(temp.id)})).json()["items"]
    titles = [i["title"] for i in temp_incs]
    assert any("Multiple abnormal readings" in t for t in titles)

    async with session_factory() as session:
        await session.execute(delete(DeviceRuleState).where(DeviceRuleState.device_id == temp.id))
        await session.commit()
