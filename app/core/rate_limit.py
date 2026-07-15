"""Redis-backed per-agent rate limiter for bursty agent traffic."""

from __future__ import annotations

from dataclasses import dataclass

import redis.asyncio as redis

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    reset_after_seconds: int


class RateLimiter:
    """Fixed-window counter per agent key, backed by Redis INCR + EXPIRE."""

    def __init__(self, client: redis.Redis, settings: Settings) -> None:
        self._client = client
        self._limit = settings.rate_limit_requests
        self._window = settings.rate_limit_window_seconds

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def window_seconds(self) -> int:
        return self._window

    def _key(self, agent_id: str) -> str:
        return f"rate_limit:agent:{agent_id}"

    async def check(self, agent_id: str) -> RateLimitResult:
        key = self._key(agent_id)
        pipe = self._client.pipeline()
        pipe.incr(key)
        pipe.ttl(key)
        count, ttl = await pipe.execute()

        if count == 1 or ttl < 0:
            await self._client.expire(key, self._window)
            ttl = self._window

        remaining = max(0, self._limit - int(count))
        allowed = int(count) <= self._limit

        if not allowed:
            logger.warning(
                "rate_limit_exceeded",
                agent_id=agent_id,
                count=int(count),
                limit=self._limit,
            )

        return RateLimitResult(
            allowed=allowed,
            limit=self._limit,
            remaining=remaining,
            reset_after_seconds=max(int(ttl), 0),
        )


async def create_redis_client(settings: Settings) -> redis.Redis:
    return redis.from_url(
        settings.redis_url,
        encoding="utf-8",
        decode_responses=True,
    )


class InMemoryRateLimiter:
    """Fallback for tests when Redis is unavailable."""

    def __init__(self, limit: int = 120, window_seconds: int = 60) -> None:
        self._limit = limit
        self._window = window_seconds
        self._counts: dict[str, int] = {}

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def window_seconds(self) -> int:
        return self._window

    async def check(self, agent_id: str) -> RateLimitResult:
        count = self._counts.get(agent_id, 0) + 1
        self._counts[agent_id] = count
        remaining = max(0, self._limit - count)
        return RateLimitResult(
            allowed=count <= self._limit,
            limit=self._limit,
            remaining=remaining,
            reset_after_seconds=self._window,
        )
