import os
import uuid
from datetime import datetime, timezone
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.infrastructure.database import get_db
from app.infrastructure.redis_streams import close_redis, get_redis_client
from app.main import app
from app.seed import seed_all

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://frostwatch:frostwatch_dev_password@localhost:5433/frostwatch",
)

DEVICE_HEADERS = {
    "X-Device-Key": "TEMP-101",
    "X-Device-Secret": "fw-dev-secret-TEMP-101",
}


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    engine = create_async_engine(TEST_DB_URL, future=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        await seed_all(session)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    # Isolate stream key for tests
    settings = get_settings()
    orig_stream = settings.redis_stream_key
    settings.redis_stream_key = f"frostwatch:test:events:{uuid.uuid4().hex[:8]}"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac

    redis = get_redis_client()
    await redis.delete(settings.redis_stream_key)
    await close_redis()
    settings.redis_stream_key = orig_stream
    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_single_event_ingestion_and_duplicate_idempotency(client: AsyncClient) -> None:
    event_id = str(uuid.uuid4())
    body = {
        "event_id": event_id,
        "device_id": "TEMP-101",
        "event_type": "temperature_reading",
        "event_timestamp": datetime.now(timezone.utc).isoformat(),
        "sequence_number": 1,
        "payload": {"temperature": 5.2, "unit": "celsius"},
    }

    r1 = await client.post("/api/v1/events", json=body, headers=DEVICE_HEADERS)
    assert r1.status_code == 202
    assert r1.json()["status"] == "accepted"
    stream_id = r1.json()["stream_id"]
    assert stream_id

    # Duplicate submission with same event_id
    r2 = await client.post("/api/v1/events", json=body, headers=DEVICE_HEADERS)
    assert r2.status_code == 202
    assert r2.json()["status"] == "duplicate"
    assert r2.json()["stream_id"] == stream_id

    # Cleanup idempotency key
    await get_redis_client().delete(f"frostwatch:idemp:{event_id}")


@pytest.mark.asyncio
async def test_single_event_validation_and_auth_rejections(client: AsyncClient) -> None:
    now = datetime.now(timezone.utc).isoformat()

    # Missing device auth -> 401
    unauth = await client.post(
        "/api/v1/events",
        json={
            "event_id": str(uuid.uuid4()),
            "event_type": "temperature_reading",
            "event_timestamp": now,
            "payload": {"temperature": 4.0},
        },
    )
    assert unauth.status_code == 401

    # Unknown event_type -> 422
    unknown_type = await client.post(
        "/api/v1/events",
        json={
            "event_id": str(uuid.uuid4()),
            "event_type": "not_a_supported_event",
            "event_timestamp": now,
            "payload": {},
        },
        headers=DEVICE_HEADERS,
    )
    assert unknown_type.status_code == 422

    # Malformed payload (out-of-bounds temperature) -> 422
    bad_payload = await client.post(
        "/api/v1/events",
        json={
            "event_id": str(uuid.uuid4()),
            "event_type": "temperature_reading",
            "event_timestamp": now,
            "payload": {"temperature": 999.0},
        },
        headers=DEVICE_HEADERS,
    )
    assert bad_payload.status_code == 422

    # Device ID mismatch -> 422
    mismatch = await client.post(
        "/api/v1/events",
        json={
            "event_id": str(uuid.uuid4()),
            "device_id": "TEMP-102",
            "event_type": "temperature_reading",
            "event_timestamp": now,
            "payload": {"temperature": 4.0},
        },
        headers=DEVICE_HEADERS,
    )
    assert mismatch.status_code == 422


@pytest.mark.asyncio
async def test_batch_ingestion_outcomes_and_size_limit(client: AsyncClient) -> None:
    now = datetime.now(timezone.utc).isoformat()
    id_valid = str(uuid.uuid4())
    id_bad = str(uuid.uuid4())

    batch = {
        "events": [
            {
                "event_id": id_valid,
                "event_type": "temperature_reading",
                "event_timestamp": now,
                "sequence_number": 10,
                "payload": {"temperature": 3.5},
            },
            {
                "event_id": id_valid,  # duplicate within same batch
                "event_type": "temperature_reading",
                "event_timestamp": now,
                "sequence_number": 10,
                "payload": {"temperature": 3.5},
            },
            {
                "event_id": id_bad,
                "event_type": "unknown_event_type",
                "event_timestamp": now,
                "payload": {},
            },
        ]
    }

    res = await client.post("/api/v1/events/batch", json=batch, headers=DEVICE_HEADERS)
    assert res.status_code == 202
    data = res.json()
    assert data["total"] == 3
    assert data["accepted_count"] == 1
    assert data["duplicate_count"] == 1
    assert data["rejected_count"] == 1
    assert [o["status"] for o in data["outcomes"]] == ["accepted", "duplicate", "rejected"]

    await get_redis_client().delete(f"frostwatch:idemp:{id_valid}")

    # Oversized batch (> 500) -> 413
    oversized = {"events": [{"event_id": str(uuid.uuid4())} for _ in range(501)]}
    over_res = await client.post("/api/v1/events/batch", json=oversized, headers=DEVICE_HEADERS)
    assert over_res.status_code == 413


@pytest.mark.asyncio
async def test_list_events_history(client: AsyncClient) -> None:
    res = await client.get("/api/v1/events", params={"limit": 10, "offset": 0})
    assert res.status_code == 200
    body = res.json()
    assert "items" in body
    assert "total" in body
