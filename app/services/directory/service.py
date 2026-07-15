"""Directory catalog queries — optimized for read-heavy agent discovery."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.enums import ComplianceState, ProviderCategory
from app.core.logging import get_logger
from app.models.provider import Provider
from app.services.directory.cache import cache_get, cache_key, cache_set

logger = get_logger(__name__)


@dataclass
class DirectoryQuery:
    category: str | None = None
    min_reputation: int = 0
    limit: int = 50
    offset: int = 0
    listed_only: bool = True
    # If True, only compliance-cleared providers (recommended for agents)
    require_cleared: bool = True


class DirectoryService:
    """List and filter agent-payable providers for agents and humans."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings | None = None,
        *,
        redis: Any | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.redis = redis

    def _to_machine_entry(self, p: Provider) -> dict[str, Any]:
        """Structured catalog entry an AI agent can parse without HTML."""
        return {
            "id": str(p.id),
            "slug": p.slug,
            "name": p.name,
            "category": p.category,
            "description": p.description,
            "listing_summary": p.listing_summary,
            "pricing": {
                "currency": "USDC",
                "per_call": str(p.price_usdc_per_call)
                if p.price_usdc_per_call is not None
                else None,
            },
            "resource_url": p.resource_url,
            "jurisdiction": p.jurisdiction,
            "settlement_preference": p.settlement_preference,
            "compliance": {
                "state": p.compliance_state,
                "cleared": p.compliance_state == ComplianceState.CLEARED.value,
                "cleared_at": p.compliance_cleared_at.isoformat()
                if p.compliance_cleared_at
                else None,
                "flag_count": p.compliance_flag_count,
            },
            "reputation": {
                "score": p.reputation_score,
                "success_rate": str(p.success_rate) if p.success_rate is not None else None,
                "avg_response_ms": p.avg_response_ms,
                "total_transactions": p.total_transactions,
                "completed_transactions": p.completed_transactions,
                "failed_transactions": p.failed_transactions,
                "updated_at": p.reputation_updated_at.isoformat()
                if p.reputation_updated_at
                else None,
                "note": (
                    "Score is computed from real settlement history and compliance "
                    "flags on a schedule — not self-reported by the provider."
                ),
            },
            "is_listed": p.is_listed,
        }

    def _to_human_entry(self, p: Provider) -> dict[str, Any]:
        """Same facts as machine, with extra prose for fintech operators."""
        machine = self._to_machine_entry(p)
        machine["human"] = {
            "headline": p.name,
            "blurb": p.listing_summary or p.description or "",
            "category_label": p.category.replace("_", " ").title(),
            "compliance_label": p.compliance_state.replace("_", " ").title(),
            "reputation_label": f"{p.reputation_score}/100",
            "pricing_label": (
                f"{p.price_usdc_per_call} USDC per call"
                if p.price_usdc_per_call is not None
                else "Pricing not listed"
            ),
            "reliability_summary": (
                f"{p.completed_transactions} successful / "
                f"{p.total_transactions} total settlements; "
                f"avg latency {p.avg_response_ms or 'n/a'} ms"
            ),
            "evaluate_hint": (
                "Use reputation (from real payments) and compliance state before "
                "integrating. Frontend UI ships in a later batch; this is the data API."
            ),
        }
        return machine

    async def search(
        self,
        query: DirectoryQuery,
        *,
        audience: str = "agent",
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Search providers. audience: agent | human (shape of payload)."""
        limit = max(1, min(query.limit, 100))
        offset = max(0, query.offset)
        min_rep = max(0, min(query.min_reputation, 100))

        key = cache_key(
            category=query.category,
            min_reputation=min_rep,
            limit=limit,
            offset=offset,
            listed_only=query.listed_only,
            audience=audience,
        )
        if use_cache:
            cached = await cache_get(self.redis, key)
            if cached is not None:
                cached["cache"] = "hit"
                return cached

        stmt = select(Provider)
        if query.listed_only:
            stmt = stmt.where(Provider.is_listed.is_(True))
        if query.require_cleared:
            stmt = stmt.where(Provider.compliance_state == ComplianceState.CLEARED.value)
        if query.category:
            stmt = stmt.where(Provider.category == query.category)
        if min_rep > 0:
            stmt = stmt.where(Provider.reputation_score >= min_rep)

        # Read path: index-friendly order (reputation desc, then name)
        stmt = (
            stmt.order_by(Provider.reputation_score.desc(), Provider.name.asc())
            .offset(offset)
            .limit(limit)
        )

        result = await self.session.execute(stmt)
        providers = list(result.scalars().all())

        mapper = self._to_human_entry if audience == "human" else self._to_machine_entry
        items = [mapper(p) for p in providers]

        payload = {
            "items": items,
            "count": len(items),
            "offset": offset,
            "limit": limit,
            "filters": {
                "category": query.category,
                "min_reputation": min_rep,
                "listed_only": query.listed_only,
                "require_cleared": query.require_cleared,
            },
            "categories": [c.value for c in ProviderCategory],
            "cache": "miss",
            "meta": {
                "description": (
                    "Machine-readable catalog of agent-payable African fintech "
                    "data/service providers."
                ),
                "reputation_note": (
                    "reputation.score is denormalized and refreshed on a schedule "
                    f"(~every {self.settings.directory_reputation_interval_seconds}s)."
                ),
            },
        }
        await cache_set(
            self.redis,
            key,
            payload,
            ttl_seconds=self.settings.directory_cache_ttl_seconds,
        )
        return payload

    async def get_by_slug(
        self,
        slug: str,
        *,
        audience: str = "agent",
    ) -> dict[str, Any] | None:
        result = await self.session.execute(
            select(Provider).where(Provider.slug == slug)
        )
        provider = result.scalar_one_or_none()
        if provider is None:
            return None
        if audience == "human":
            return self._to_human_entry(provider)
        return self._to_machine_entry(provider)

    async def upsert_listing_fields(
        self,
        provider: Provider,
        *,
        category: str | None = None,
        price_usdc_per_call: Decimal | None = None,
        resource_url: str | None = None,
        is_listed: bool | None = None,
        listing_summary: str | None = None,
        description: str | None = None,
    ) -> Provider:
        if category is not None:
            provider.category = category
        if price_usdc_per_call is not None:
            provider.price_usdc_per_call = price_usdc_per_call
        if resource_url is not None:
            provider.resource_url = resource_url
        if is_listed is not None:
            provider.is_listed = is_listed
        if listing_summary is not None:
            provider.listing_summary = listing_summary
        if description is not None:
            provider.description = description
        await self.session.flush()
        return provider
