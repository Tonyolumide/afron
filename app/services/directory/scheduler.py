"""Background reputation recompute loop (hourly by default).

Started from app lifespan. Failures are logged; the process keeps running.
"""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.db.session import async_session_factory
from app.services.directory.cache import cache_invalidate_all
from app.services.directory.reputation import ReputationService

logger = get_logger(__name__)


async def reputation_recompute_once(redis: Any | None = None) -> int:
    """Single full recompute + directory cache bust."""
    factory = async_session_factory()
    async with factory() as session:
        try:
            svc = ReputationService(session)
            count = await svc.recompute_all()
            await session.commit()
        except Exception:
            await session.rollback()
            raise
    deleted = await cache_invalidate_all(redis)
    logger.info("directory_reputation_job_done", providers=count, cache_keys_deleted=deleted)
    return count


async def reputation_scheduler_loop(
    stop_event: asyncio.Event,
    settings: Settings | None = None,
    redis: Any | None = None,
) -> None:
    settings = settings or get_settings()
    interval = max(60, settings.directory_reputation_interval_seconds)
    logger.info("directory_reputation_scheduler_started", interval_seconds=interval)

    # Optional: run once shortly after boot so scores are not all zero forever
    if settings.directory_reputation_run_on_startup:
        try:
            await reputation_recompute_once(redis=redis)
        except Exception as exc:
            logger.exception("directory_reputation_startup_failed", error=str(exc))

    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
            break  # stop requested
        except TimeoutError:
            pass
        if stop_event.is_set():
            break
        try:
            await reputation_recompute_once(redis=redis)
        except Exception as exc:
            logger.exception("directory_reputation_job_failed", error=str(exc))

    logger.info("directory_reputation_scheduler_stopped")
