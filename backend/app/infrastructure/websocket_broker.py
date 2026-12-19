import asyncio
from datetime import datetime, timezone
import json
from typing import Any
from fastapi import WebSocket
import redis.asyncio as aioredis
import structlog

from app.core.config import get_settings
from app.infrastructure.redis_streams import get_redis_client

logger = structlog.get_logger(__name__)


async def publish_live_update(
    *,
    event_type: str,
    data: dict[str, Any],
    client: aioredis.Redis | None = None,
) -> None:
    """Publish a committed live update envelope to the shared Redis pub/sub channel."""
    settings = get_settings()
    redis = client or get_redis_client()
    message = json.dumps(
        {
            "type": event_type,
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "data": data,
        },
        separators=(",", ":"),
    )
    await redis.publish(settings.redis_pubsub_channel, message)


class OperationsConnectionManager:
    """Tracks active WebSocket clients and fans out Redis pub/sub messages."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._listener_task: asyncio.Task | None = None

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def broadcast_raw(self, raw_message: str) -> None:
        dead: list[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_text(raw_message)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)

    async def start_redis_listener(self) -> None:
        if self._listener_task is not None and not self._listener_task.done():
            return
        self._listener_task = asyncio.create_task(self._listen_loop())

    async def stop_redis_listener(self) -> None:
        if self._listener_task is not None:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
            self._listener_task = None

    async def _listen_loop(self) -> None:
        settings = get_settings()
        while True:
            pubsub = None
            sub_client = None
            try:
                sub_client = aioredis.from_url(
                    settings.redis_url,
                    encoding="utf-8",
                    decode_responses=True,
                )
                pubsub = sub_client.pubsub()
                await pubsub.subscribe(settings.redis_pubsub_channel)
                async for msg in pubsub.listen():
                    if msg.get("type") == "message" and msg.get("data"):
                        await self.broadcast_raw(str(msg["data"]))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("ws_redis_listener_error", error=str(exc))
                await asyncio.sleep(2)
            finally:
                if pubsub is not None:
                    await pubsub.aclose()
                if sub_client is not None:
                    await sub_client.aclose()


ws_manager = OperationsConnectionManager()
