from datetime import datetime, timezone
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.infrastructure.database import check_db_health
from app.infrastructure.redis_streams import check_redis_health

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def health_live() -> dict[str, str]:
    """Process liveness check (does not probe external dependencies)."""
    return {
        "status": "ok",
        "service": "frostwatch-api",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/ready")
async def health_ready() -> JSONResponse:
    """Dependency readiness check verifying PostgreSQL and Redis connectivity."""
    db_ok, db_error = await check_db_health()
    redis_ok, redis_error = await check_redis_health()

    all_ok = db_ok and redis_ok
    payload = {
        "status": "ok" if all_ok else "degraded",
        "service": "frostwatch-api",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dependencies": {
            "postgres": {"status": "ok" if db_ok else "error", **({"error": db_error} if db_error else {})},
            "redis": {"status": "ok" if redis_ok else "error", **({"error": redis_error} if redis_error else {})},
        },
    }
    return JSONResponse(status_code=200 if all_ok else 503, content=payload)
