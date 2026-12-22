import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import uuid
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
import structlog

from app.api.dashboard import router as dashboard_router
from app.api.devices import router as devices_router
from app.api.events import router as events_router
from app.api.health import router as health_router
from app.api.incidents import router as incidents_router
from app.api.operators import router as operators_router
from app.api.rules import router as rules_router
from app.api.websocket import router as websocket_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.infrastructure.database import close_db
from app.infrastructure.redis_streams import close_redis, get_redis_client
from app.infrastructure.websocket_broker import ws_manager
from app.services.auto_simulator import auto_simulator
from app.workers.device_monitor import run_forever as run_device_monitor
from app.workers.event_worker import EventWorker
from app.workers.notification_worker import run_forever as run_notification_worker

settings = get_settings()
configure_logging(settings.log_level)
logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize shared clients on startup and close them cleanly on shutdown."""
    get_redis_client()
    await ws_manager.start_redis_listener()

    embedded_tasks: list[asyncio.Task] = []
    if settings.run_embedded_workers:
        event_worker = EventWorker()
        embedded_tasks.extend(
            [
                asyncio.create_task(event_worker.run_forever()),
                asyncio.create_task(run_notification_worker()),
                asyncio.create_task(run_device_monitor()),
            ]
        )
        logger.info("embedded_workers_started", count=len(embedded_tasks))

    logger.info("api_startup_complete", app_env=settings.app_env)
    try:
        yield
    finally:
        for task in embedded_tasks:
            task.cancel()
        for task in embedded_tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        await auto_simulator.stop()
        await ws_manager.stop_redis_listener()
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
app.include_router(events_router)
app.include_router(operators_router)
app.include_router(rules_router)
app.include_router(incidents_router)
app.include_router(dashboard_router)
app.include_router(websocket_router)


@app.get("/")
async def root() -> dict[str, str]:
    return {"service": settings.app_name, "status": "running"}
