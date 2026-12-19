import asyncio
from datetime import datetime, timezone
import random
import uuid
from sqlalchemy import select, update
import structlog

from app.infrastructure.database import AsyncSessionLocal
from app.infrastructure.redis_streams import enqueue_event_idempotent
from app.models import Device, Incident, Rule

logger = structlog.get_logger(__name__)


class AutoSimulator:
    """Simulation-only background task that keeps selected devices online and emits telemetry."""

    def __init__(self) -> None:
        self.enabled: bool = False
        self.interval_seconds: int = 8
        self.device_keys: list[str] = []
        self.cycles_run: int = 0
        self.last_run_at: str | None = None
        self._task: asyncio.Task | None = None

    def status(self) -> dict:
        return {
            "enabled": self.enabled,
            "interval_seconds": self.interval_seconds,
            "device_keys": self.device_keys,
            "cycles_run": self.cycles_run,
            "last_run_at": self.last_run_at,
        }

    def start(self, *, device_keys: list[str] | None = None, interval_seconds: int = 8) -> dict:
        self.interval_seconds = max(3, min(60, interval_seconds))
        if device_keys:
            self.device_keys = list(dict.fromkeys(device_keys))
        elif not self.device_keys:
            self.device_keys = ["TEMP-101"]
        self.enabled = True
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())
        return self.status()

    async def stop(self) -> dict:
        self.enabled = False
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        return self.status()

    async def _run_cycle(self) -> None:
        if not self.device_keys:
            return
        now = datetime.now(timezone.utc)
        async with AsyncSessionLocal() as session:
            devices = (
                await session.execute(select(Device).where(Device.device_key.in_(self.device_keys)))
            ).scalars().all()

            device_ids = [d.id for d in devices]
            for dev in devices:
                dev.status = "online"
                dev.last_seen_at = now
                dev.updated_at = now

            if device_ids:
                offline_rule_ids = (
                    await session.execute(
                        select(Rule.id).where(Rule.event_type.in_(["device_offline", "gateway_offline"]))
                    )
                ).scalars().all()
                if offline_rule_ids:
                    await session.execute(
                        update(Incident)
                        .where(
                            Incident.device_id.in_(device_ids),
                            Incident.rule_id.in_(offline_rule_ids),
                            Incident.status.in_(["open", "acknowledged"]),
                        )
                        .values(
                            status="resolved",
                            resolved_at=now,
                            resolution_note="Device active in Auto-Mode",
                            updated_at=now,
                        )
                    )

            await session.commit()

            for dev in devices:
                if dev.category == "temperature_sensor":
                    ev_type = "temperature_reading"
                    payload = {"temperature": round(random.uniform(2.0, 5.5), 1), "unit": "celsius"}
                elif dev.category == "humidity_sensor":
                    ev_type = "humidity_reading"
                    payload = {"humidity": round(random.uniform(45.0, 65.0), 1)}
                elif dev.category == "gps_tracker":
                    ev_type = "vehicle_location_updated"
                    payload = {
                        "latitude": round(12.97 + random.uniform(-0.02, 0.02), 4),
                        "longitude": round(77.59 + random.uniform(-0.02, 0.02), 4),
                        "speed_kmh": round(random.uniform(40.0, 75.0), 1),
                    }
                else:
                    ev_type = "device_heartbeat"
                    payload = {"uptime_seconds": 3600 + self.cycles_run * self.interval_seconds}

                ev_id = str(uuid.uuid4())
                await enqueue_event_idempotent(
                    event_id=ev_id,
                    envelope={
                        "event_id": ev_id,
                        "device_id": str(dev.id),
                        "device_key": dev.device_key,
                        "event_type": ev_type,
                        "event_timestamp": now.isoformat(),
                        "received_at": now.isoformat(),
                        "sequence_number": self.cycles_run + 1,
                        "payload": payload,
                    },
                )

        self.cycles_run += 1
        self.last_run_at = now.isoformat()

    async def _loop(self) -> None:
        logger.info(
            "auto_simulator_started",
            device_keys=self.device_keys,
            interval_seconds=self.interval_seconds,
        )
        while self.enabled:
            try:
                await self._run_cycle()
            except asyncio.CancelledError:
                break
            except Exception as exc:  # noqa: BLE001
                logger.warning("auto_simulator_cycle_error", error=str(exc))
            await asyncio.sleep(self.interval_seconds)
        logger.info("auto_simulator_stopped")


auto_simulator = AutoSimulator()
