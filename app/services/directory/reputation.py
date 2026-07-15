"""Scheduled reputation scoring from real settlement + compliance history.

WHY NOT LIVE ON EVERY REQUEST
-----------------------------
Agents will hit discovery frequently before choosing a provider. Computing
aggregates over Transaction history on each request would thrash the DB under
load. We write denormalized reputation columns on Provider hourly (configurable)
and serve reads from those columns (+ Redis cache on the catalog).

SCORING (0–100) — plain language for operators
----------------------------------------------
  • Success rate   (0–50): share of completed vs failed settlements
  • Latency        (0–30): average request→confirm ms (faster is better)
  • Compliance     (0–20): onboarding state + historical flag count penalty

Cold-start providers (no txs) get a neutral baseline if compliance-cleared,
else low score so they do not dominate discovery.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.enums import ComplianceState, EntityStatus
from app.core.logging import get_logger
from app.models.compliance_check import ComplianceCheck
from app.models.provider import Provider
from app.models.transaction import Transaction

logger = get_logger(__name__)


class ReputationService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()

    async def recompute_all(self) -> int:
        """Recompute reputation for every provider. Returns count updated."""
        result = await self.session.execute(select(Provider))
        providers = list(result.scalars().all())
        for provider in providers:
            await self.recompute_provider(provider)
        await self.session.flush()
        logger.info("reputation_recomputed_all", count=len(providers))
        return len(providers)

    async def recompute_provider(self, provider: Provider) -> Provider:
        """Update denormalized reputation fields on a single provider."""
        stats = await self._tx_stats(str(provider.id))
        flag_count = await self._compliance_flag_count(str(provider.id))

        total = stats["total"]
        completed = stats["completed"]
        failed = stats["failed"]
        avg_ms = stats["avg_response_ms"]

        provider.total_transactions = total
        provider.completed_transactions = completed
        provider.failed_transactions = failed
        provider.avg_response_ms = avg_ms
        provider.compliance_flag_count = flag_count

        denom = completed + failed
        if denom > 0:
            success_rate = Decimal(completed) / Decimal(denom)
        else:
            success_rate = None
        provider.success_rate = success_rate

        score = self._score(
            success_rate=success_rate,
            avg_response_ms=avg_ms,
            total=total,
            compliance_state=provider.compliance_state,
            compliance_flag_count=flag_count,
        )
        provider.reputation_score = score
        provider.reputation_updated_at = datetime.now(UTC)

        logger.debug(
            "reputation_provider_updated",
            provider_id=str(provider.id),
            score=score,
            total=total,
            success_rate=str(success_rate) if success_rate is not None else None,
        )
        return provider

    def _score(
        self,
        *,
        success_rate: Decimal | None,
        avg_response_ms: int | None,
        total: int,
        compliance_state: str,
        compliance_flag_count: int,
    ) -> int:
        # --- Success (0–50) ---
        if total == 0 or success_rate is None:
            success_pts = 25.0 if compliance_state == ComplianceState.CLEARED.value else 10.0
        else:
            success_pts = float(success_rate) * 50.0

        # --- Latency (0–30): 0ms → 30, >=5000ms → 0 ---
        if avg_response_ms is None or total == 0:
            latency_pts = 15.0  # unknown / cold start
        else:
            # linear decay
            latency_pts = max(0.0, 30.0 * (1.0 - min(avg_response_ms, 5000) / 5000.0))

        # --- Compliance (0–20) ---
        if compliance_state == ComplianceState.CLEARED.value:
            compliance_pts = 20.0
        elif compliance_state == ComplianceState.FLAGGED.value:
            compliance_pts = 8.0
        elif compliance_state == ComplianceState.MANUAL_REVIEW.value:
            compliance_pts = 5.0
        elif compliance_state == ComplianceState.BLOCKED.value:
            compliance_pts = 0.0
        else:
            compliance_pts = 5.0  # pending_review

        # Penalty for historical flags (cap at -10)
        penalty = min(10.0, float(compliance_flag_count) * 2.0)
        compliance_pts = max(0.0, compliance_pts - penalty)

        total_score = int(round(success_pts + latency_pts + compliance_pts))
        return max(0, min(100, total_score))

    async def _tx_stats(self, provider_id: str) -> dict:
        """Aggregate settlement outcomes and latency from Transaction history.

        Counts use SQL aggregates (index-friendly). Latency is averaged in
        Python for portability across Postgres and SQLite test runs.
        """
        result = await self.session.execute(
            select(
                func.count().label("total"),
                func.sum(
                    case((Transaction.status == EntityStatus.COMPLETED, 1), else_=0)
                ).label("completed"),
                func.sum(
                    case((Transaction.status == EntityStatus.FAILED, 1), else_=0)
                ).label("failed"),
            ).where(Transaction.provider_id == provider_id)
        )
        row = result.one()
        total = int(row.total or 0)
        completed = int(row.completed or 0)
        failed = int(row.failed or 0)

        avg_ms: int | None = None
        if total > 0:
            lat_result = await self.session.execute(
                select(Transaction.request_at, Transaction.confirmed_at).where(
                    Transaction.provider_id == provider_id,
                    Transaction.request_at.is_not(None),
                    Transaction.confirmed_at.is_not(None),
                )
            )
            samples: list[float] = []
            for req_at, conf_at in lat_result.all():
                if req_at is None or conf_at is None:
                    continue
                if req_at.tzinfo is None:
                    req_at = req_at.replace(tzinfo=UTC)
                if conf_at.tzinfo is None:
                    conf_at = conf_at.replace(tzinfo=UTC)
                delta_ms = (conf_at - req_at).total_seconds() * 1000.0
                if delta_ms >= 0:
                    samples.append(delta_ms)
            if samples:
                avg_ms = int(round(sum(samples) / len(samples)))

        return {
            "total": total,
            "completed": completed,
            "failed": failed,
            "avg_response_ms": avg_ms,
        }

    async def _compliance_flag_count(self, provider_id: str) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(ComplianceCheck)
            .where(ComplianceCheck.provider_id == provider_id)
            .where(
                ComplianceCheck.compliance_state.in_(
                    [
                        ComplianceState.FLAGGED.value,
                        ComplianceState.BLOCKED.value,
                        ComplianceState.MANUAL_REVIEW.value,
                    ]
                )
            )
        )
        return int(result.scalar_one() or 0)
