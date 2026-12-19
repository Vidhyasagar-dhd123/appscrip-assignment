import asyncio
import json
from typing import Any, Awaitable, cast
import redis.asyncio as aioredis
from redis.exceptions import ResponseError

from app.core.config import get_settings

_redis_client: aioredis.Redis | None = None
_redis_loop: asyncio.AbstractEventLoop | None = None

_ENQUEUE_IDEMPOTENT_LUA = """
local idemp_key = KEYS[1]
local stream_key = KEYS[2]
local ttl = tonumber(ARGV[1])
local data = ARGV[2]

local existing = redis.call('GET', idemp_key)
if existing then
    return {'duplicate', existing}
end

local stream_id = redis.call('XADD', stream_key, '*', 'data', data)
redis.call('SET', idemp_key, stream_id, 'EX', ttl)
return {'accepted', stream_id}
"""


def get_redis_client() -> aioredis.Redis:
    """Return the shared async Redis client, initializing lazily if needed."""
    global _redis_client, _redis_loop
    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    if _redis_client is None or (_redis_loop is not None and current_loop is not _redis_loop):
        settings = get_settings()
        _redis_client = aioredis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
        _redis_loop = current_loop
    return _redis_client


async def enqueue_event_idempotent(
    *,
    event_id: str,
    envelope: dict,
    client: aioredis.Redis | None = None,
) -> tuple[str, str]:
    """Atomically claim an event_id and XADD the validated event to Redis Streams."""
    settings = get_settings()
    redis = client or get_redis_client()
    idemp_key = f"frostwatch:idemp:{event_id}"
    payload_json = json.dumps(envelope, separators=(",", ":"))
    raw_eval = redis.eval(
        _ENQUEUE_IDEMPOTENT_LUA,
        2,
        idemp_key,
        settings.redis_stream_key,
        str(settings.redis_idempotency_ttl_seconds),
        payload_json,
    )
    result = await cast(Awaitable[list[Any]], raw_eval)
    return str(result[0]), str(result[1])


async def ensure_consumer_group(
    *,
    stream_key: str | None = None,
    group_name: str | None = None,
    client: aioredis.Redis | None = None,
) -> None:
    """Create the Redis Stream consumer group idempotently."""
    settings = get_settings()
    redis = client or get_redis_client()
    s_key = stream_key or settings.redis_stream_key
    g_name = group_name or settings.redis_consumer_group
    try:
        await redis.xgroup_create(name=s_key, groupname=g_name, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def get_stream_metrics(client: aioredis.Redis | None = None) -> dict:
    """Return stream length, pending count, and DLQ length/items."""
    settings = get_settings()
    redis = client or get_redis_client()
    stream_len = await redis.xlen(settings.redis_stream_key)
    dlq_len = await redis.xlen(settings.redis_dlq_stream_key)

    pending_count = 0
    try:
        pending_info = await redis.xpending(settings.redis_stream_key, settings.redis_consumer_group)
        if isinstance(pending_info, dict):
            pending_count = int(pending_info.get("pending", 0))
    except ResponseError:
        pending_count = 0

    dlq_entries = await redis.xrevrange(settings.redis_dlq_stream_key, count=10)
    recent_dlq = [{"stream_id": entry_id, **fields} for entry_id, fields in dlq_entries]

    return {
        "stream_key": settings.redis_stream_key,
        "consumer_group": settings.redis_consumer_group,
        "stream_length": stream_len,
        "pending_count": pending_count,
        "dlq_length": dlq_len,
        "recent_dlq": recent_dlq,
    }


async def check_redis_health() -> tuple[bool, str | None]:
    """Verify Redis connectivity using PING."""
    try:
        client = get_redis_client()
        pong = await client.ping()
        if pong:
            return True, None
        return False, "Redis PING returned falsy"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


async def close_redis() -> None:
    """Close the shared Redis client on shutdown."""
    global _redis_client
    if _redis_client is not None:
        try:
            await _redis_client.aclose()
        except RuntimeError:
            pass
        finally:
            _redis_client = None
