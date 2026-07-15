"""Health check service — probes DB and Redis without business logic."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.core.config import Settings
from app.core.logging import get_logger
from app.schemas.common import HealthResponse

logger = get_logger(__name__)


async def check_database(session: AsyncSession) -> str:
    try:
        await session.execute(text("SELECT 1"))
        return "ok"
    except Exception as exc:
        logger.error("health_db_failed", error=str(exc))
        return "error"


async def check_redis(redis_client: object | None) -> str:
    if redis_client is None:
        return "skipped"
    try:
        pong = await redis_client.ping()  # type: ignore[attr-defined]
        return "ok" if pong else "error"
    except Exception as exc:
        logger.error("health_redis_failed", error=str(exc))
        return "error"


async def build_health_response(
    settings: Settings,
    session: AsyncSession,
    redis_client: object | None = None,
) -> HealthResponse:
    db_status = await check_database(session)
    redis_status = await check_redis(redis_client)

    overall = "ok" if db_status == "ok" and redis_status in {"ok", "skipped"} else "degraded"

    return HealthResponse(
        status=overall,
        app=settings.app_name,
        env=settings.app_env,
        version=__version__,
        database=db_status,
        redis=redis_status,
        timestamp=datetime.now(UTC),
    )
