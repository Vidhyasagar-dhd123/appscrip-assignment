from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app

client = TestClient(app)


def test_health_live() -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "frostwatch-api"
    assert "X-Correlation-ID" in response.headers


def test_health_ready_ok() -> None:
    with (
        patch("app.api.health.check_db_health", new=AsyncMock(return_value=(True, None))),
        patch("app.api.health.check_redis_health", new=AsyncMock(return_value=(True, None))),
    ):
        response = client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["dependencies"]["postgres"]["status"] == "ok"
    assert body["dependencies"]["redis"]["status"] == "ok"


def test_health_ready_degraded_when_postgres_down() -> None:
    with (
        patch("app.api.health.check_db_health", new=AsyncMock(return_value=(False, "connection refused"))),
        patch("app.api.health.check_redis_health", new=AsyncMock(return_value=(True, None))),
    ):
        response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["postgres"]["status"] == "error"
    assert body["dependencies"]["postgres"]["error"] == "connection refused"
    assert body["dependencies"]["redis"]["status"] == "ok"


def test_health_ready_degraded_when_redis_down() -> None:
    with (
        patch("app.api.health.check_db_health", new=AsyncMock(return_value=(True, None))),
        patch("app.api.health.check_redis_health", new=AsyncMock(return_value=(False, "redis unreachable"))),
    ):
        response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["postgres"]["status"] == "ok"
    assert body["dependencies"]["redis"]["status"] == "error"


def test_database_url_normalization_for_cloud_providers() -> None:
    s1 = Settings(database_url="postgres://user:pass@host:5432/db?sslmode=require")
    assert s1.database_url == "postgresql+asyncpg://user:pass@host:5432/db?ssl=require"

    s2 = Settings(database_url="postgresql://user:pass@host:5432/db")
    assert s2.database_url == "postgresql+asyncpg://user:pass@host:5432/db"
