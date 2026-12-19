import asyncio
import structlog

from app.infrastructure.database import AsyncSessionLocal
from app.services.health_monitor_service import scan_offline_devices
from app.services.incident_service import escalate_overdue_critical_incidents

logger = structlog.get_logger(__name__)


async def run_monitor_cycle() -> None:
    """Run one offline-device scan and one critical-incident escalation sweep."""
    async with AsyncSessionLocal() as session:
        offline_keys = await scan_offline_devices(session)
        escalated = await escalate_overdue_critical_incidents(session)
        if offline_keys or escalated:
            logger.info(
                "device_monitor_cycle",
                offline_transitioned=offline_keys,
                escalated_incidents=escalated,
            )


async def run_forever(interval_seconds: int = 15) -> None:
    while True:
        try:
            await run_monitor_cycle()
        except asyncio.CancelledError:
            break
        except Exception as exc:  # noqa: BLE001
            logger.error("device_monitor_error", error=str(exc))
        await asyncio.sleep(interval_seconds)


if __name__ == "__main__":
    asyncio.run(run_forever())
