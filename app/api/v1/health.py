"""Health check endpoints."""

from fastapi import APIRouter, Request

from app.core.dependencies import DbSessionDep, SettingsDep
from app.schemas.common import HealthResponse
from app.services.health import build_health_response

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness and dependency health",
)
async def health(
    request: Request,
    settings: SettingsDep,
    db: DbSessionDep,
) -> HealthResponse:
    redis_client = getattr(request.app.state, "redis", None)
    return await build_health_response(settings, db, redis_client)


@router.get(
    "/health/live",
    summary="Process liveness (no dependency checks)",
)
async def liveness() -> dict[str, str]:
    return {"status": "ok"}
