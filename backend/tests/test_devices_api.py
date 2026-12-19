import os
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.infrastructure.database import get_db
from app.main import app
from app.seed import seed_all

TEST_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://frostwatch:frostwatch_dev_password@localhost:5433/frostwatch",
)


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
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_list_locations(client: AsyncClient) -> None:
    res = await client.get("/api/v1/locations")
    assert res.status_code == 200
    locations = res.json()
    assert len(locations) == 5
    kinds = [loc["kind"] for loc in locations]
    assert kinds.count("warehouse") == 2
    assert kinds.count("vehicle") == 3


@pytest.mark.asyncio
async def test_list_and_filter_devices(client: AsyncClient) -> None:
    res = await client.get("/api/v1/devices")
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 32
    assert len(body["items"]) == 32

    temp_res = await client.get("/api/v1/devices", params={"category": "temperature_sensor"})
    assert temp_res.status_code == 200
    assert temp_res.json()["total"] == 10

    search_res = await client.get("/api/v1/devices", params={"search": "TEMP-101"})
    assert search_res.status_code == 200
    assert search_res.json()["total"] == 1
    assert search_res.json()["items"][0]["device_key"] == "TEMP-101"


@pytest.mark.asyncio
async def test_get_device_detail_by_key_and_uuid(client: AsyncClient) -> None:
    by_key = await client.get("/api/v1/devices/TEMP-101")
    assert by_key.status_code == 200
    detail = by_key.json()
    assert detail["device_key"] == "TEMP-101"
    assert isinstance(detail["recent_events"], list)

    by_uuid = await client.get(f"/api/v1/devices/{detail['id']}")
    assert by_uuid.status_code == 200
    assert by_uuid.json()["device_key"] == "TEMP-101"

    missing = await client.get("/api/v1/devices/UNKNOWN-999")
    assert missing.status_code == 404
