import os
import uuid
from datetime import datetime, timezone
import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models import (
    Device,
    DeviceEvent,
    Incident,
    Location,
    Operator,
    OperatorRole,
    Organization,
    Rule,
)
from app.seed import seed_all

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://frostwatch:frostwatch_dev_password@localhost:5433/frostwatch",
)


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    engine = create_async_engine(TEST_DB_URL, future=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_seed_is_idempotent_and_matches_inventory(db_session: AsyncSession) -> None:
    first_counts = await seed_all(db_session)
    second_counts = await seed_all(db_session)

    assert first_counts == second_counts
    assert first_counts == {
        "organizations": 1,
        "locations": 5,
        "devices": 32,
        "operators": 11,
        "rules": 12,
    }

    # Verify location breakdown: 2 warehouses, 3 vehicles
    wh_count = await db_session.scalar(select(func.count()).where(Location.kind == "warehouse"))
    veh_count = await db_session.scalar(select(func.count()).where(Location.kind == "vehicle"))
    assert wh_count == 2
    assert veh_count == 3

    # Verify 6 distinct operator roles
    roles = (await db_session.execute(select(OperatorRole.role_name).distinct())).scalars().all()
    assert len(roles) == 6


@pytest.mark.asyncio
async def test_event_id_unique_constraint(db_session: AsyncSession) -> None:
    await seed_all(db_session)
    device = (await db_session.execute(select(Device).limit(1))).scalar_one()

    shared_event_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    e1 = DeviceEvent(
        event_id=shared_event_id,
        device_id=device.id,
        event_type="temperature_reading",
        event_timestamp=now,
        received_at=now,
        payload={"temperature": 4.2, "unit": "celsius"},
    )
    e2 = DeviceEvent(
        event_id=shared_event_id,
        device_id=device.id,
        event_type="temperature_reading",
        event_timestamp=now,
        received_at=now,
        payload={"temperature": 4.2, "unit": "celsius"},
    )

    db_session.add(e1)
    await db_session.commit()

    db_session.add(e2)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # Cleanup
    await db_session.delete(e1)
    await db_session.commit()


@pytest.mark.asyncio
async def test_active_incident_partial_unique_constraint(db_session: AsyncSession) -> None:
    await seed_all(db_session)
    device = (await db_session.execute(select(Device).limit(1))).scalar_one()
    rule = (await db_session.execute(select(Rule).limit(1))).scalar_one()

    resolved_inc = Incident(
        device_id=device.id,
        rule_id=rule.id,
        title="Resolved historical incident",
        severity="major",
        status="resolved",
    )
    open_inc = Incident(
        device_id=device.id,
        rule_id=rule.id,
        title="Active open incident",
        severity="major",
        status="open",
    )
    duplicate_active = Incident(
        device_id=device.id,
        rule_id=rule.id,
        title="Duplicate active incident",
        severity="major",
        status="acknowledged",
    )

    db_session.add_all([resolved_inc, open_inc])
    await db_session.commit()

    db_session.add(duplicate_active)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # Cleanup
    await db_session.delete(open_inc)
    await db_session.delete(resolved_inc)
    await db_session.commit()
