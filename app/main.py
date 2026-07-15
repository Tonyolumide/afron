"""FastAPI application entrypoint."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.rate_limit import RateLimiter, create_redis_client
from app.db.session import dispose_engine, init_engine
from app.middleware.request_context import RequestContextMiddleware
from app.services.directory.scheduler import reputation_scheduler_loop

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings)
    from app.core.db_url import database_host, should_use_ssl

    logger.info(
        "startup",
        env=settings.app_env,
        app=settings.app_name,
        db_host=database_host(settings.database_url) or "MISSING",
        db_ssl=should_use_ssl(settings.database_url),
    )
    try:
        init_engine(settings)
    except Exception:
        logger.exception("db_engine_init_failed")
        raise

    redis_client = None
    try:
        redis_client = await create_redis_client(settings)
        await redis_client.ping()
        app.state.redis = redis_client
        app.state.rate_limiter = RateLimiter(redis_client, settings)
        logger.info("redis_connected")
    except Exception as exc:
        # Allow boot without Redis in dev/tests; rate limit falls back in deps
        logger.warning("redis_unavailable", error=str(exc))
        app.state.redis = None
        app.state.rate_limiter = None

    # Directory reputation scheduler (hourly denormalized scores)
    stop_event = asyncio.Event()
    scheduler_task: asyncio.Task | None = None
    if settings.directory_scheduler_enabled:
        scheduler_task = asyncio.create_task(
            reputation_scheduler_loop(
                stop_event,
                settings=settings,
                redis=getattr(app.state, "redis", None),
            ),
            name="directory-reputation-scheduler",
        )
        app.state.directory_scheduler_stop = stop_event
        app.state.directory_scheduler_task = scheduler_task

    yield

    if scheduler_task is not None:
        stop_event.set()
        try:
            await asyncio.wait_for(scheduler_task, timeout=5.0)
        except (TimeoutError, asyncio.CancelledError):
            scheduler_task.cancel()

    if redis_client is not None:
        await redis_client.aclose()
    await dispose_engine()
    logger.info("shutdown")


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version=__version__,
        debug=settings.app_debug,
        lifespan=lifespan,
        docs_url="/docs" if not settings.is_prod else None,
        redoc_url="/redoc" if not settings.is_prod else None,
    )

    application.add_middleware(RequestContextMiddleware)

    origins = settings.cors_origin_list
    if origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["X-Request-Id", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
        )

    application.include_router(api_v1_router)

    @application.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "service": settings.app_name,
            "version": __version__,
            "docs": "/docs",
            "health": "/api/v1/health",
            "directory": "/api/v1/directory/providers",
        }

    return application


app = create_app()
