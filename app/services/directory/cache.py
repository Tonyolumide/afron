"""Redis cache helpers for public directory discovery (read-heavy path)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

CACHE_PREFIX = "directory:discovery:v1"


def cache_key(
    *,
    category: str | None,
    min_reputation: int,
    limit: int,
    offset: int,
    listed_only: bool,
    audience: str,
) -> str:
    raw = json.dumps(
        {
            "category": category,
            "min_reputation": min_reputation,
            "limit": limit,
            "offset": offset,
            "listed_only": listed_only,
            "audience": audience,
        },
        sort_keys=True,
    )
    digest = hashlib.sha256(raw.encode()).hexdigest()[:24]
    return f"{CACHE_PREFIX}:{audience}:{digest}"


async def cache_get(redis: Any | None, key: str) -> dict[str, Any] | None:
    if redis is None:
        return None
    try:
        value = await redis.get(key)
        if not value:
            return None
        return json.loads(value)
    except Exception as exc:
        logger.warning("directory_cache_get_failed", error=str(exc))
        return None


async def cache_set(
    redis: Any | None,
    key: str,
    payload: dict[str, Any],
    *,
    ttl_seconds: int,
) -> None:
    if redis is None:
        return
    try:
        await redis.set(key, json.dumps(payload, default=str), ex=ttl_seconds)
    except Exception as exc:
        logger.warning("directory_cache_set_failed", error=str(exc))


async def cache_invalidate_all(redis: Any | None) -> int:
    """Best-effort invalidation after reputation recompute (SCAN + DEL)."""
    if redis is None:
        return 0
    deleted = 0
    try:
        cursor = 0
        pattern = f"{CACHE_PREFIX}:*"
        while True:
            cursor, keys = await redis.scan(cursor=cursor, match=pattern, count=100)
            if keys:
                deleted += await redis.delete(*keys)
            if cursor == 0:
                break
    except Exception as exc:
        logger.warning("directory_cache_invalidate_failed", error=str(exc))
    return deleted
