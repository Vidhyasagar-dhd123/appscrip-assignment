import os
import uuid
from datetime import datetime, timedelta, timezone
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.infrastructure.database import get_db
from app.infrastructure.redis_streams import close_redis, ensure_consumer_group, get_redis_client
from app.main import app
from app.models import Device, DeviceEvent, Outbox
from app.seed import seed_all
from app.workers.event_worker import EventWorker

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://frostwatch:frostwatch_dev_password@localhost:5433/frostwatch",
)

DEVICE_HEADERS = {
    "X-Device-Key": "TEMP-101",
    "X-Device-Secret": "fw-dev-secret-TEMP-101",
}


@pytest_asyncio.fixture
async def worker_env():
    engine = create_async_engine(TEST_DB_URL, future=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        await seed_all(session)
        device = (await session.execute(select(Device).where(Device.device_key == "TEMP-101"))).scalar_one()

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    settings = get_settings()
    orig_stream = settings.redis_stream_key
    orig_dlq = settings.redis_dlq_stream_key
    orig_group = settings.redis_consumer_group
    suffix = uuid.uuid4().hex[:8]
    settings.redis_stream_key = f"frostwatch:test:worker:{suffix}"
    settings.redis_dlq_stream_key = f"frostwatch:test:dlq:{suffix}"
    settings.redis_consumer_group = f"test-group-{suffix}"

    redis = get_redis_client()
    created_event_ids: list[uuid.UUID] = []

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac, session_factory, redis, device, created_event_ids

    # Cleanup DB and Redis
    async with session_factory() as session:
        if created_event_ids:
            await session.execute(delete(DeviceEvent).where(DeviceEvent.event_id.in_(created_event_ids)))
            keys = [f"event.processed:{eid}" for eid in created_event_ids]
            await session.execute(delete(Outbox).where(Outbox.message_key.in_(keys)))
            await session.commit()

    for eid in created_event_ids:
        await redis.delete(f"frostwatch:idemp:{eid}")
    await redis.delete(settings.redis_stream_key, settings.redis_dlq_stream_key)
    await close_redis()

    settings.redis_stream_key = orig_stream
    settings.redis_dlq_stream_key = orig_dlq
    settings.redis_consumer_group = orig_group
    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_worker_persists_event_and_replays_safely(worker_env) -> None:
    client, session_factory, redis, _device, created_ids = worker_env
    event_id = uuid.uuid4()
    created_ids.append(event_id)

    res = await client.post(
        "/api/v1/events",
        json={
            "event_id": str(event_id),
            "event_type": "temperature_reading",
            "event_timestamp": datetime.now(timezone.utc).isoformat(),
            "sequence_number": 42,
            "payload": {"temperature": 4.8, "unit": "celsius"},
        },
        headers=DEVICE_HEADERS,
    )
    assert res.status_code == 202

    worker = EventWorker(consumer_name="test-c1", session_factory=session_factory, redis_client=redis)
    processed = await worker.run_once(count=10, block_ms=None, reclaim_idle_ms=0)
    assert processed == 1

    # Verify DB persistence + Outbox
    async with session_factory() as session:
        ev = (await session.execute(select(DeviceEvent).where(DeviceEvent.event_id == event_id))).scalar_one()
        assert ev.payload["temperature"] == 4.8
        assert ev.sequence_number == 42

        ob = (
            await session.execute(select(Outbox).where(Outbox.message_key == f"event.processed:{event_id}"))
        ).scalar_one()
        assert ob.topic == "event.processed"

    # Simulate replay after Redis idempotency expiry (commit-before-ack scenario)
    await redis.delete(f"frostwatch:idemp:{event_id}")
    res_replay = await client.post(
        "/api/v1/events",
        json={
            "event_id": str(event_id),
            "event_type": "temperature_reading",
            "event_timestamp": datetime.now(timezone.utc).isoformat(),
            "sequence_number": 42,
            "payload": {"temperature": 4.8, "unit": "celsius"},
        },
        headers=DEVICE_HEADERS,
    )
    assert res_replay.status_code == 202
    processed_replay = await worker.run_once(count=10, block_ms=None, reclaim_idle_ms=0)
    assert processed_replay == 1

    async with session_factory() as session:
        count = await session.scalar(select(func.count()).where(DeviceEvent.event_id == event_id))
        assert count == 1


@pytest.mark.asyncio
async def test_worker_reclaims_abandoned_pending_message(worker_env) -> None:
    client, session_factory, redis, _device, created_ids = worker_env
    settings = get_settings()
    event_id = uuid.uuid4()
    created_ids.append(event_id)

    await ensure_consumer_group(client=redis)
    res = await client.post(
        "/api/v1/events",
        json={
            "event_id": str(event_id),
            "event_type": "temperature_reading",
            "event_timestamp": datetime.now(timezone.utc).isoformat(),
            "payload": {"temperature": 6.1},
        },
        headers=DEVICE_HEADERS,
    )
    assert res.status_code == 202

    # Consumer-1 reads but crashes before XACK
    read_res = await redis.xreadgroup(
        groupname=settings.redis_consumer_group,
        consumername="crashed-consumer",
        streams={settings.redis_stream_key: ">"},
        count=1,
    )
    assert len(read_res) == 1

    # Consumer-2 reclaims with min_idle_ms=0
    worker2 = EventWorker(consumer_name="recovery-consumer", session_factory=session_factory, redis_client=redis)
    reclaimed = await worker2.run_once(count=10, block_ms=None, reclaim_idle_ms=0)
    assert reclaimed == 1

    pending = await redis.xpending(settings.redis_stream_key, settings.redis_consumer_group)
    assert pending["pending"] == 0


@pytest.mark.asyncio
async def test_worker_drains_500_event_batch(worker_env) -> None:
    client, session_factory, redis, _device, created_ids = worker_env
    base_time = datetime.now(timezone.utc) - timedelta(minutes=30)
    events = []
    for idx in range(500):
        eid = uuid.uuid4()
        created_ids.append(eid)
        events.append(
            {
                "event_id": str(eid),
                "event_type": "temperature_reading",
                "event_timestamp": (base_time + timedelta(seconds=idx)).isoformat(),
                "sequence_number": idx + 1,
                "payload": {"temperature": 3.0 + (idx % 5) * 0.1},
            }
        )

    batch_res = await client.post("/api/v1/events/batch", json={"events": events}, headers=DEVICE_HEADERS)
    assert batch_res.status_code == 202
    assert batch_res.json()["accepted_count"] == 500

    worker = EventWorker(consumer_name="batch-worker", session_factory=session_factory, redis_client=redis)
    total_processed = 0
    for _ in range(15):
        n = await worker.run_once(count=100, block_ms=None, reclaim_idle_ms=60000)
        total_processed += n
        if n == 0:
            break
    assert total_processed == 500

    async with session_factory() as session:
        persisted = await session.scalar(select(func.count()).where(DeviceEvent.event_id.in_(created_ids)))
        assert persisted == 500


@pytest.mark.asyncio
async def test_worker_moves_malformed_stream_message_to_dlq(worker_env) -> None:
    _client, session_factory, redis, _device, _created_ids = worker_env
    settings = get_settings()
    await ensure_consumer_group(client=redis)
    await redis.xadd(settings.redis_stream_key, {"data": "{not-valid-json"})

    worker = EventWorker(consumer_name="dlq-worker", session_factory=session_factory, redis_client=redis)
    processed = await worker.run_once(count=10, block_ms=None, reclaim_idle_ms=0)
    assert processed == 0

    dlq_len = await redis.xlen(settings.redis_dlq_stream_key)
    assert dlq_len == 1
    pending = await redis.xpending(settings.redis_stream_key, settings.redis_consumer_group)
    assert pending["pending"] == 0
