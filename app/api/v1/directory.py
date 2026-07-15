"""Provider directory APIs.

Public (no auth):
  GET /api/v1/directory/providers          — machine catalog for agents
  GET /api/v1/directory/providers/{slug}

Human data API (no auth; UI in Batch 6):
  GET /api/v1/directory/human/providers
  GET /api/v1/directory/human/providers/{slug}

Admin (JWT):
  PATCH /api/v1/directory/admin/providers/{id}
  POST  /api/v1/directory/admin/reputation/refresh
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select

from app.core.dependencies import CurrentDashboardUserDep, DbSessionDep, SettingsDep
from app.core.enums import ProviderCategory
from app.core.logging import get_logger
from app.models.provider import Provider
from app.schemas.directory import (
    DirectoryListResponse,
    ProviderListingUpdate,
    ReputationRefreshResponse,
)
from app.services.directory.cache import cache_invalidate_all
from app.services.directory.reputation import ReputationService
from app.services.directory.service import DirectoryQuery, DirectoryService

logger = get_logger(__name__)

router = APIRouter(prefix="/directory", tags=["directory"])


def _redis(request: Request):
    return getattr(request.app.state, "redis", None)


def _svc(db, settings, request: Request) -> DirectoryService:
    return DirectoryService(db, settings, redis=_redis(request))


def _parse_category(category: str | None) -> str | None:
    if category is None or category == "":
        return None
    try:
        return ProviderCategory(category).value
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid category. Allowed: {[c.value for c in ProviderCategory]}",
        ) from exc


# ---------------------------------------------------------------------------
# Public agent discovery (machine-readable, cached)
# ---------------------------------------------------------------------------


@router.get("/providers", response_model=DirectoryListResponse)
async def list_providers_for_agents(
    request: Request,
    db: DbSessionDep,
    settings: SettingsDep,
    category: str | None = Query(default=None, description="Filter by ProviderCategory"),
    min_reputation: int = Query(default=0, ge=0, le=100),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> DirectoryListResponse:
    """Public catalog for AI agents — no authentication required.

    Optimized read path: filters on denormalized reputation + category indexes,
    response cached in Redis when available.
    """
    svc = _svc(db, settings, request)
    payload = await svc.search(
        DirectoryQuery(
            category=_parse_category(category),
            min_reputation=min_reputation,
            limit=limit,
            offset=offset,
            listed_only=True,
            require_cleared=True,
        ),
        audience="agent",
        use_cache=True,
    )
    return DirectoryListResponse(**payload)


@router.get("/providers/{slug}")
async def get_provider_for_agents(
    slug: str,
    request: Request,
    db: DbSessionDep,
    settings: SettingsDep,
) -> dict:
    svc = _svc(db, settings, request)
    item = await svc.get_by_slug(slug, audience="agent")
    if item is None:
        raise HTTPException(status_code=404, detail="Provider not found")
    if not item.get("is_listed") or not item.get("compliance", {}).get("cleared"):
        # Hide non-listable from public agent API
        raise HTTPException(status_code=404, detail="Provider not found")
    return item


# ---------------------------------------------------------------------------
# Human evaluation data API (same facts; richer labels — frontend later)
# ---------------------------------------------------------------------------


@router.get("/human/providers", response_model=DirectoryListResponse)
async def list_providers_for_humans(
    request: Request,
    db: DbSessionDep,
    settings: SettingsDep,
    category: str | None = None,
    min_reputation: int = Query(default=0, ge=0, le=100),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    include_uncleared: bool = Query(
        default=False,
        description="If true, include non-cleared providers for internal evaluation",
    ),
) -> DirectoryListResponse:
    """Data for a human directory page (fintechs evaluating integrations).

    No HTML — Batch 6 frontend will consume this. Structure includes a
    ``human`` object with labels and evaluation hints.
    """
    svc = _svc(db, settings, request)
    payload = await svc.search(
        DirectoryQuery(
            category=_parse_category(category),
            min_reputation=min_reputation,
            limit=limit,
            offset=offset,
            listed_only=True,
            require_cleared=not include_uncleared,
        ),
        audience="human",
        use_cache=True,
    )
    return DirectoryListResponse(**payload)


@router.get("/human/providers/{slug}")
async def get_provider_for_humans(
    slug: str,
    request: Request,
    db: DbSessionDep,
    settings: SettingsDep,
) -> dict:
    svc = _svc(db, settings, request)
    item = await svc.get_by_slug(slug, audience="human")
    if item is None:
        raise HTTPException(status_code=404, detail="Provider not found")
    return item


@router.get("/categories")
async def list_categories() -> dict:
    """Static category taxonomy for agent/human clients."""
    return {
        "categories": [
            {"id": c.value, "label": c.value.replace("_", " ").title()}
            for c in ProviderCategory
        ]
    }


# ---------------------------------------------------------------------------
# Admin (JWT) — listing management + forced reputation refresh
# ---------------------------------------------------------------------------


@router.patch("/admin/providers/{provider_id}")
async def update_listing(
    provider_id: str,
    body: ProviderListingUpdate,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    request: Request,
) -> dict:
    provider = (
        await db.execute(select(Provider).where(Provider.id == provider_id))
    ).scalar_one_or_none()
    if provider is None:
        raise HTTPException(status_code=404, detail="Provider not found")

    if body.category is not None:
        _parse_category(body.category)

    svc = _svc(db, settings, request)
    provider = await svc.upsert_listing_fields(
        provider,
        category=body.category,
        price_usdc_per_call=body.price_usdc_per_call,
        resource_url=body.resource_url,
        is_listed=body.is_listed,
        listing_summary=body.listing_summary,
        description=body.description,
    )
    await cache_invalidate_all(_redis(request))
    logger.info(
        "directory_listing_updated",
        provider_id=provider_id,
        actor=user.get("sub"),
    )
    return await svc.get_by_slug(provider.slug, audience="human") or {}


@router.post(
    "/admin/reputation/refresh",
    response_model=ReputationRefreshResponse,
)
async def refresh_reputation(
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    request: Request,
) -> ReputationRefreshResponse:
    """Manually recompute all provider reputation scores (also runs on schedule)."""
    svc = ReputationService(db)
    count = await svc.recompute_all()
    deleted = await cache_invalidate_all(_redis(request))
    return ReputationRefreshResponse(
        providers_updated=count,
        message=f"Recomputed {count} providers; invalidated {deleted} cache keys",
    )
