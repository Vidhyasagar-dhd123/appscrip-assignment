import asyncio
import structlog

from app.infrastructure.database import AsyncSessionLocal
from app.services.notification_service import process_pending_notifications

logger = structlog.get_logger(__name__)


async def run_forever(interval_seconds: int = 5) -> None:
    logger.info("notification_worker_started")
    while True:
        try:
            async with AsyncSessionLocal() as session:
                result = await process_pending_notifications(session)
                if result["processed"] > 0:
                    logger.info("notification_cycle_complete", **result)
        except asyncio.CancelledError:
            break
        except Exception as exc:  # noqa: BLE001
            logger.error("notification_worker_error", error=str(exc))
        await asyncio.sleep(interval_seconds)


if __name__ == "__main__":
    asyncio.run(run_forever())
