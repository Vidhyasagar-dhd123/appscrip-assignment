import redis.asyncio as aioredis
from app.core.config import get_settings

_redis_client: aioredis.Redis | None = None


def get_redis_client() -> aioredis.Redis:
    """Return the shared async Redis client, initializing lazily if needed."""
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = aioredis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis_client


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
        await _redis_client.aclose()
        _redis_client = None
