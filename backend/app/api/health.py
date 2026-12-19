from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database import check_db_health, get_db
from app.infrastructure.redis_streams import check_redis_health, get_stream_metrics
from app.models import Device, Incident, Rule
from app.services.auto_simulator import auto_simulator
from app.services.health_monitor_service import scan_offline_devices

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def health_live() -> dict[str, str]:
    """Process liveness check (does not probe external dependencies)."""
    return {
        "status": "ok",
        "service": "frostwatch-api",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/health/ready")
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


@router.get("/api/v1/operations/queue")
async def queue_metrics() -> dict:
    """Return Redis Streams queue depth, pending count, and DLQ status."""
    return await get_stream_metrics()


@router.post("/api/v1/operations/simulate-offline/{device_key}")
async def simulate_device_offline(
    device_key: str,
    session: AsyncSession = Depends(get_db),
) -> dict:
    """Simulation-only hook: age last_seen_at past expected_interval and run offline scan."""
    device = (await session.execute(select(Device).where(Device.device_key == device_key))).scalar_one_or_none()
    if device is None:
        raise HTTPException(status_code=404, detail=f"Device '{device_key}' not found")
    device.last_seen_at = datetime.now(timezone.utc) - timedelta(
        seconds=device.expected_interval_seconds + 30
    )
    await session.commit()
    transitioned = await scan_offline_devices(session)
    return {"transitioned_offline": transitioned}


class AutoModeRequest(BaseModel):
    enabled: bool
    device_keys: list[str] = []
    interval_seconds: int = 8


@router.get("/api/v1/operations/auto-mode")
async def get_auto_mode() -> dict:
    """Return current status of the simulation-only Auto-Mode background generator."""
    return auto_simulator.status()


@router.post("/api/v1/operations/auto-mode")
async def set_auto_mode(payload: AutoModeRequest) -> dict:
    """Enable or disable the simulation-only Auto-Mode fleet generator for selected devices."""
    if payload.enabled:
        return auto_simulator.start(
            device_keys=payload.device_keys,
            interval_seconds=payload.interval_seconds,
        )
    return await auto_simulator.stop()


@router.post("/api/v1/operations/bring-all-online")
async def bring_all_devices_online(session: AsyncSession = Depends(get_db)) -> dict:
    """Simulation-only helper: restore all devices to online with fresh last_seen_at."""
    now = datetime.now(timezone.utc)
    await session.execute(update(Device).values(status="online", last_seen_at=now, updated_at=now))
    offline_rule_ids = (
        await session.execute(
            select(Rule.id).where(Rule.event_type.in_(["device_offline", "gateway_offline"]))
        )
    ).scalars().all()
    if offline_rule_ids:
        await session.execute(
            update(Incident)
            .where(
                Incident.rule_id.in_(offline_rule_ids),
                Incident.status.in_(["open", "acknowledged"]),
            )
            .values(
                status="resolved",
                resolved_at=now,
                resolution_note="Restored via simulation bring-all-online",
                updated_at=now,
            )
        )
    await session.commit()
    return {"status": "ok", "updated_at": now.isoformat()}
