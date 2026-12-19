import os
import uuid
from datetime import datetime, timedelta, timezone
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.infrastructure.database import get_db
from app.main import app
from app.models import AuditLog, Device, DeviceEvent, Incident, IncidentEvent, Notification, Outbox
from app.seed import seed_all
from app.services.event_processor import process_stream_envelope
from app.services.health_monitor_service import scan_offline_devices

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://frostwatch:frostwatch_dev_password@localhost:5433/frostwatch",
)


@pytest_asyncio.fixture
async def health_env():
    engine = create_async_engine(TEST_DB_URL, future=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    now = datetime.now(timezone.utc)
    async with session_factory() as session:
        await seed_all(session)
        # Ensure all seeded devices are freshly online, except TEMP-103 which we will test
        await session.execute(update(Device).values(status="online", last_seen_at=now))
        await session.commit()
        dev = (await session.execute(select(Device).where(Device.device_key == "TEMP-103"))).scalar_one()

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    created_event_ids: list[uuid.UUID] = []

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac, session_factory, dev.id, created_event_ids

    async with session_factory() as session:
        await session.execute(update(Device).values(status="online", last_seen_at=datetime.now(timezone.utc)))
        inc_ids = (
            await session.execute(
                select(Incident.id).where(
                    (Incident.device_id == dev.id) | (Incident.title.ilike("%offline%"))
                )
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
        await session.execute(
            delete(DeviceEvent).where(
                (DeviceEvent.device_id == dev.id)
                | (DeviceEvent.event_type.in_(["device_offline", "gateway_offline"]))
            )
        )
        await session.execute(delete(AuditLog).where(AuditLog.action.in_(["device_offline", "device_reconnected"])))
        if created_event_ids:
            await session.execute(
                delete(Outbox).where(Outbox.message_key.in_([f"event.processed:{e}" for e in created_event_ids]))
            )
        await session.commit()

    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_offline_detection_buffered_events_and_reconnect_heartbeat(health_env) -> None:
    client, session_factory, dev_id, created_ids = health_env
    now = datetime.now(timezone.utc)

    # Make only TEMP-103 stale
    async with session_factory() as session:
        dev = await session.get(Device, dev_id)
        assert dev is not None
        dev.last_seen_at = now - timedelta(seconds=120)
        await session.commit()

    # 1. Scan transitions TEMP-103 offline once and creates offline incident
    async with session_factory() as session:
        transitioned = await scan_offline_devices(session, now=now)
        assert transitioned == ["TEMP-103"]

        # Second scan is idempotent (already offline)
        transitioned_again = await scan_offline_devices(session, now=now + timedelta(seconds=60))
        assert "TEMP-103" not in transitioned_again

        dev = await session.get(Device, dev_id)
        assert dev is not None
        assert dev.status == "offline"
        prev_last_seen = dev.last_seen_at

    # 2. Old buffered event arrives while offline: persisted with original timestamp, does NOT mark online or roll last_seen_at back
    old_ts = now - timedelta(hours=2)
    buf_eid = uuid.uuid4()
    created_ids.append(buf_eid)
    async with session_factory() as session:
        await process_stream_envelope(
            session,
            {
                "event_id": str(buf_eid),
                "device_id": str(dev_id),
                "device_key": "TEMP-103",
                "event_type": "temperature_reading",
                "event_timestamp": old_ts.isoformat(),
                "received_at": now.isoformat(),
                "payload": {"temperature": 4.0},
            },
            stream_id="99-0",
        )
        dev = await session.get(Device, dev_id)
        assert dev is not None
        assert dev.status == "offline"
        assert dev.last_seen_at == prev_last_seen

    # 3. Authenticated reconnect heartbeat restores online state and resolves offline incident
    hb_res = await client.post(
        "/api/v1/devices/TEMP-103/heartbeat",
        headers={
            "X-Device-Key": "TEMP-103",
            "X-Device-Secret": "fw-dev-secret-TEMP-103",
        },
    )
    assert hb_res.status_code == 200
    assert hb_res.json()["status"] == "online"
    assert hb_res.json()["reconnected"] is True

    # Offline incident should now be resolved
    inc_res = await client.get("/api/v1/incidents", params={"device_id": str(dev_id), "status": "open"})
    assert inc_res.json()["total"] == 0
