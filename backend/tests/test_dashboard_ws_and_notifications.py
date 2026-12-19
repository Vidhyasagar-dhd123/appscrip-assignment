import os
import uuid
from datetime import datetime, timedelta, timezone
import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.infrastructure.database import get_db
from app.main import app
from app.models import Notification
from app.seed import seed_all
from app.services.notification_service import process_pending_notifications

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://frostwatch:frostwatch_dev_password@localhost:5433/frostwatch",
)


@pytest_asyncio.fixture
async def dash_env():
    engine = create_async_engine(TEST_DB_URL, future=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        await seed_all(session)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac, session_factory

    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_dashboard_snapshot(dash_env) -> None:
    client, _sf = dash_env
    res = await client.get("/api/v1/dashboard/snapshot")
    assert res.status_code == 200
    data = res.json()
    assert data["summary"]["online_devices"] + data["summary"]["offline_devices"] == 32
    assert "role_context" in data
    assert data["summary"]["enabled_rules"] >= 12
    assert "queue" in data
    assert "recent_incidents" in data
    assert "recent_events" in data
    assert "recent_notifications" in data


@pytest.mark.asyncio
async def test_notification_delivery_and_failure_retry(dash_env) -> None:
    _client, session_factory = dash_env
    notif_ok_id = uuid.uuid4()
    notif_fail_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    async with session_factory() as session:
        session.add_all(
            [
                Notification(
                    id=notif_ok_id,
                    incident_id=None,
                    action="test_ok",
                    recipient="warehouse_operator",
                    channel="in_app",
                    status="pending",
                    attempts=0,
                    created_at=now,
                ),
                Notification(
                    id=notif_fail_id,
                    incident_id=None,
                    action="test_fail",
                    recipient="fail_stub",
                    channel="in_app",
                    status="pending",
                    attempts=0,
                    created_at=now,
                ),
            ]
        )
        await session.commit()

        res = await process_pending_notifications(session, now=now, force_fail=False, max_attempts=2)
        assert res["sent"] >= 1
        assert res["failed"] >= 1

        ok_row = await session.get(Notification, notif_ok_id)
        fail_row = await session.get(Notification, notif_fail_id)
        assert ok_row is not None and ok_row.status == "sent"
        assert fail_row is not None and fail_row.status == "retrying"
        assert fail_row.last_error == "Simulated notification provider failure"

        # Second attempt hits max_attempts=2 -> failed
        await process_pending_notifications(
            session, now=now + timedelta(minutes=5), force_fail=False, max_attempts=2
        )
        await session.refresh(fail_row)
        assert fail_row.status == "failed"

        await session.execute(delete(Notification).where(Notification.id.in_([notif_ok_id, notif_fail_id])))
        await session.commit()


def test_websocket_auth_rejection() -> None:
    client = TestClient(app)
    with pytest.raises(Exception):
        with client.websocket_connect("/ws/operations?operator=unknown.user"):
            pass
