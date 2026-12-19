from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import uuid
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
import structlog

from app.api.devices import router as devices_router
from app.api.health import router as health_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.infrastructure.database import close_db
from app.infrastructure.redis_streams import close_redis, get_redis_client

settings = get_settings()
configure_logging(settings.log_level)
logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize shared clients on startup and close them cleanly on shutdown."""
    get_redis_client()
    logger.info("api_startup_complete", app_env=settings.app_env)
    try:
        yield
    finally:
        await close_redis()
        await close_db()
        logger.info("api_shutdown_complete")


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="FrostWatch Cold-Chain Operations Platform API",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next) -> Response:
    """Attach a correlation ID to each request and structured log context."""
    correlation_id = request.headers.get("X-Correlation-ID", str(uuid.uuid4()))
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(
        correlation_id=correlation_id,
        method=request.method,
        path=request.url.path,
    )
    response: Response = await call_next(request)
    response.headers["X-Correlation-ID"] = correlation_id
    return response


app.include_router(health_router)
app.include_router(devices_router)


@app.get("/")
async def root() -> dict[str, str]:
    return {"service": settings.app_name, "status": "running"}
