import asyncio
import json
import os
import signal
import socket
import structlog

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.infrastructure.database import AsyncSessionLocal, close_db
from app.infrastructure.redis_streams import close_redis, ensure_consumer_group, get_redis_client
from app.infrastructure.websocket_broker import publish_live_update
from app.services.event_processor import process_stream_envelope

logger = structlog.get_logger(__name__)


class EventWorker:
    """Redis Streams consumer-group worker with commit-before-ack, reclaim, and DLQ."""

    def __init__(
        self,
        *,
        consumer_name: str | None = None,
        session_factory=AsyncSessionLocal,
        redis_client=None,
    ) -> None:
        self.settings = get_settings()
        self.consumer_name = consumer_name or f"{socket.gethostname()}-{os.getpid()}"
        self.session_factory = session_factory
        self._redis = redis_client
        self._running = True

    @property
    def redis(self):
        return self._redis or get_redis_client()

    async def initialize(self) -> None:
        await ensure_consumer_group(
            stream_key=self.settings.redis_stream_key,
            group_name=self.settings.redis_consumer_group,
            client=self.redis,
        )

    async def _send_to_dlq(self, stream_id: str, raw_fields: dict, error: str) -> None:
        await self.redis.xadd(
            self.settings.redis_dlq_stream_key,
            {
                "original_stream_id": stream_id,
                "error": error[:500],
                "raw_data": str(raw_fields.get("data", "")),
            },
        )
        await self.redis.xack(
            self.settings.redis_stream_key,
            self.settings.redis_consumer_group,
            stream_id,
        )

    async def _handle_message(self, stream_id: str, fields: dict) -> bool:
        raw_data = fields.get("data")
        if not raw_data:
            logger.warning("worker_dlq_empty_payload", stream_id=stream_id)
            await self._send_to_dlq(stream_id, fields, "Missing 'data' field in stream entry")
            return False

        try:
            envelope = json.loads(raw_data)
            if not isinstance(envelope, dict) or "event_id" not in envelope:
                raise ValueError("Invalid event envelope structure")
        except Exception as exc:  # noqa: BLE001
            logger.warning("worker_dlq_malformed_json", stream_id=stream_id, error=str(exc))
            await self._send_to_dlq(stream_id, fields, f"Malformed envelope: {exc}")
            return False

        try:
            async with self.session_factory() as session:
                inserted = await process_stream_envelope(session, envelope, stream_id=stream_id)
            # Acknowledge ONLY after PostgreSQL transaction commits
            await self.redis.xack(
                self.settings.redis_stream_key,
                self.settings.redis_consumer_group,
                stream_id,
            )
            await self.redis.delete(f"frostwatch:retry:{stream_id}")
            if inserted:
                try:
                    await publish_live_update(
                        event_type="event.processed",
                        data={
                            "event_id": envelope.get("event_id"),
                            "device_key": envelope.get("device_key"),
                            "event_type": envelope.get("event_type"),
                            "received_at": envelope.get("received_at"),
                        },
                        client=self.redis,
                    )
                except Exception as pub_exc:  # noqa: BLE001
                    logger.warning("live_publish_failed", error=str(pub_exc))
            logger.info(
                "worker_event_processed",
                stream_id=stream_id,
                event_id=envelope.get("event_id"),
                inserted=inserted,
            )
            return True
        except Exception as exc:  # noqa: BLE001
            retry_key = f"frostwatch:retry:{stream_id}"
            attempts = await self.redis.incr(retry_key)
            await self.redis.expire(retry_key, 3600)
            logger.error(
                "worker_event_failed",
                stream_id=stream_id,
                attempts=attempts,
                error=str(exc),
            )
            if attempts >= self.settings.worker_max_retries:
                await self._send_to_dlq(stream_id, fields, f"Max retries exceeded: {exc}")
                await self.redis.delete(retry_key)
            return False

    async def reclaim_pending(self, *, min_idle_ms: int | None = None, count: int = 50) -> int:
        """Reclaim abandoned pending messages via XAUTOCLAIM and process them."""
        idle_ms = self.settings.worker_reclaim_idle_ms if min_idle_ms is None else min_idle_ms
        result = await self.redis.xautoclaim(
            name=self.settings.redis_stream_key,
            groupname=self.settings.redis_consumer_group,
            consumername=self.consumer_name,
            min_idle_time=idle_ms,
            start_id="0-0",
            count=count,
        )
        # redis-py returns (next_start_id, messages, deleted_ids)
        messages = result[1] if len(result) > 1 else []
        processed = 0
        for stream_id, fields in messages:
            if await self._handle_message(stream_id, fields):
                processed += 1
        return processed

    async def run_once(self, *, count: int = 50, block_ms: int | None = None, reclaim_idle_ms: int | None = None) -> int:
        """Reclaim pending messages and process one batch of new stream messages."""
        await self.initialize()
        total = await self.reclaim_pending(min_idle_ms=reclaim_idle_ms, count=count)
        entries = await self.redis.xreadgroup(
            groupname=self.settings.redis_consumer_group,
            consumername=self.consumer_name,
            streams={self.settings.redis_stream_key: ">"},
            count=count,
            block=block_ms,
        )
        for _stream, messages in entries:
            for stream_id, fields in messages:
                if await self._handle_message(stream_id, fields):
                    total += 1
        return total

    async def run_forever(self) -> None:
        """Main worker loop."""
        await self.initialize()
        logger.info("event_worker_started", consumer=self.consumer_name)
        while self._running:
            try:
                await self.run_once(count=50, block_ms=2000)
            except asyncio.CancelledError:
                break
            except Exception as exc:  # noqa: BLE001
                logger.error("event_worker_loop_error", error=str(exc))
                await asyncio.sleep(2)

    def stop(self) -> None:
        self._running = False


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    worker = EventWorker()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, worker.stop)
        except NotImplementedError:
            # Windows event loops do not support add_signal_handler for all signals
            pass

    try:
        await worker.run_forever()
    finally:
        await close_redis()
        await close_db()
        logger.info("event_worker_stopped")


if __name__ == "__main__":
    asyncio.run(main())
