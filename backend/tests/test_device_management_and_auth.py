import os
import uuid
from fastapi import Depends, FastAPI
from fastapi.exceptions import HTTPException
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.auth import authenticate_device
from app.infrastructure.database import get_db
from app.main import app
from app.models import AuditLog, Device
from app.seed import seed_all

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://frostwatch:frostwatch_dev_password@localhost:5433/frostwatch",
)


@pytest_asyncio.fixture
async def db_session_factory():
    engine = create_async_engine(TEST_DB_URL, future=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        await seed_all(session)
    yield session_factory
    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session_factory) -> AsyncClient:
    async def override_get_db():
        async with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_list_operators(client: AsyncClient) -> None:
    res = await client.get("/api/v1/operators")
    assert res.status_code == 200
    operators = res.json()
    assert len(operators) == 11
    roles = {r for op in operators for r in op["roles"]}
    assert roles == {
        "operations_manager",
        "warehouse_operator",
        "fleet_dispatcher",
        "maintenance_technician",
        "quality_compliance_officer",
        "system_administrator",
    }


@pytest.mark.asyncio
async def test_register_and_update_device_with_role_checks(
    client: AsyncClient, db_session_factory
) -> None:
    locations = (await client.get("/api/v1/locations")).json()
    wh_id = locations[0]["id"]
    unique_key = f"TEMP-TEST-{uuid.uuid4().hex[:6].upper()}"

    payload = {
        "device_key": unique_key,
        "name": "Test Provisioned Sensor",
        "category": "temperature_sensor",
        "location_id": wh_id,
        "expected_interval_seconds": 45,
    }

    # Missing operator header -> 401
    unauth = await client.post("/api/v1/devices", json=payload)
    assert unauth.status_code == 401

    # Non-admin operator -> 403
    forbidden = await client.post(
        "/api/v1/devices",
        json=payload,
        headers={"X-Operator-Login": "wh.op1"},
    )
    assert forbidden.status_code == 403

    # System administrator -> 201 + one-time secret
    created = await client.post(
        "/api/v1/devices",
        json=payload,
        headers={"X-Operator-Login": "sys.admin"},
    )
    assert created.status_code == 201
    body = created.json()
    assert body["device"]["device_key"] == unique_key
    assert body["device_secret"].startswith("fw-")
    device_id = body["device"]["id"]

    # Detail endpoint never exposes secret
    detail = (await client.get(f"/api/v1/devices/{unique_key}")).json()
    assert "device_secret" not in detail
    assert "secret_hash" not in detail

    # Update device as sys.admin
    updated = await client.patch(
        f"/api/v1/devices/{unique_key}",
        json={"name": "Updated Test Sensor", "expected_interval_seconds": 30},
        headers={"X-Operator-Login": "sys.admin"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Updated Test Sensor"
    assert updated.json()["expected_interval_seconds"] == 30

    # Verify audit entries exist and clean up
    async with db_session_factory() as session:
        audits = (
            await session.execute(
                select(AuditLog).where(AuditLog.entity_id == device_id)
            )
        ).scalars().all()
        actions = {a.action for a in audits}
        assert "device_registered" in actions
        assert "device_configuration_updated" in actions

        await session.execute(delete(AuditLog).where(AuditLog.entity_id == device_id))
        await session.execute(delete(Device).where(Device.device_key == unique_key))
        await session.commit()


@pytest.mark.asyncio
async def test_authenticate_device_dependency(db_session_factory) -> None:
    async with db_session_factory() as session:
        # Valid seeded credential
        device = await authenticate_device(
            x_device_key="TEMP-101",
            x_device_secret="fw-dev-secret-TEMP-101",
            session=session,
        )
        assert device.device_key == "TEMP-101"

        # Invalid secret
        with pytest.raises(HTTPException) as exc_info:
            await authenticate_device(
                x_device_key="TEMP-101",
                x_device_secret="wrong-secret",
                session=session,
            )
        assert exc_info.value.status_code == 401

        # Missing headers
        with pytest.raises(HTTPException) as exc_missing:
            await authenticate_device(
                x_device_key=None,
                x_device_secret=None,
                session=session,
            )
        assert exc_missing.value.status_code == 401
