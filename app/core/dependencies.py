"""FastAPI dependency injection wiring."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.rate_limit import InMemoryRateLimiter, RateLimiter
from app.core.security import (
    HEADER_API_KEY,
    HEADER_SIGNATURE,
    HEADER_TIMESTAMP,
    TokenValidationError,
    hash_api_key,
    is_timestamp_fresh,
    safe_decode_access_token,
    verify_hmac_signature,
)
from app.db.session import get_db_session
from app.models.agent import Agent

logger = get_logger(__name__)

bearer_scheme = HTTPBearer(auto_error=False)

SettingsDep = Annotated[Settings, Depends(get_settings)]
DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]


async def get_rate_limiter(request: Request) -> RateLimiter | InMemoryRateLimiter:
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        # Tests / degraded mode
        return InMemoryRateLimiter()
    return limiter


RateLimiterDep = Annotated[RateLimiter | InMemoryRateLimiter, Depends(get_rate_limiter)]


async def get_current_agent(
    request: Request,
    db: DbSessionDep,
    settings: SettingsDep,
    rate_limiter: RateLimiterDep,
    x_api_key: Annotated[str | None, Header(alias=HEADER_API_KEY)] = None,
    x_timestamp: Annotated[str | None, Header(alias=HEADER_TIMESTAMP)] = None,
    x_signature: Annotated[str | None, Header(alias=HEADER_SIGNATURE)] = None,
) -> Agent:
    """Authenticate machine clients via API key + HMAC request signature.

    Required headers:
      - X-API-Key
      - X-Timestamp  (unix seconds)
      - X-Signature  (hex HMAC-SHA256 of canonical request)
    """
    if not x_api_key or not x_timestamp or not x_signature:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing agent authentication headers "
            f"({HEADER_API_KEY}, {HEADER_TIMESTAMP}, {HEADER_SIGNATURE})",
        )

    if not is_timestamp_fresh(x_timestamp, settings.agent_hmac_timestamp_tolerance_seconds):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Request timestamp outside allowed tolerance",
        )

    key_hash = hash_api_key(x_api_key)
    result = await db.execute(select(Agent).where(Agent.api_key_hash == key_hash))
    agent = result.scalar_one_or_none()
    if agent is None or not agent.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key or inactive agent",
        )

    body = await request.body()
    path = request.url.path
    if request.url.query:
        path = f"{path}?{request.url.query}"

    if not agent.hmac_secret:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Agent HMAC secret not configured",
        )

    if not verify_hmac_signature(
        secret=agent.hmac_secret,
        method=request.method,
        path=path,
        timestamp=x_timestamp,
        body=body,
        provided_signature=x_signature,
    ):
        logger.warning("agent_hmac_invalid", agent_id=str(agent.id))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid request signature",
        )

    # Per-agent rate limit (bursty agent patterns)
    rl = await rate_limiter.check(str(agent.id))
    if not rl.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded for agent",
            headers={
                "X-RateLimit-Limit": str(rl.limit),
                "X-RateLimit-Remaining": str(rl.remaining),
                "Retry-After": str(rl.reset_after_seconds),
            },
        )

    request.state.agent_id = str(agent.id)
    return agent


async def get_current_dashboard_user(
    settings: SettingsDep,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ] = None,
) -> dict[str, Any]:
    """Authenticate human dashboard users via Bearer JWT.

    Cookie/session auth is intentionally not supported — agents cannot use it,
    and dashboard clients use Authorization: Bearer <token>.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer JWT required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = safe_decode_access_token(credentials.credentials, settings)
    except TokenValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    if payload.get("typ") != "access" or payload.get("aud") != "dashboard":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token audience",
        )
    return payload


# Type aliases for route signatures
CurrentAgentDep = Annotated[Agent, Depends(get_current_agent)]
CurrentDashboardUserDep = Annotated[dict[str, Any], Depends(get_current_dashboard_user)]


async def yield_settings() -> AsyncGenerator[Settings, None]:
    yield get_settings()
