"""Reconciliation report generator for compliance officers and auditors.

Artifact answers, for any date range:
  • Total USDC settled (completed x402 txs in range)
  • Total NGN paid out (completed bridge payouts)
  • Exchange rates used
  • Pending / failed-retry items still open
  • Line-level USDC tx → NGN payout traceability
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.enums import EntityStatus, NgnPayoutState
from app.models.ngn_payout import NgnPayout, NgnPayoutSource
from app.models.transaction import Transaction


@dataclass
class ReconciliationLine:
    transaction_id: str
    onchain_tx_hash: str | None
    usdc_amount: str
    usdc_confirmed_at: str | None
    provider_id: str
    payout_id: str | None
    payout_state: str | None
    ngn_amount: str | None
    exchange_rate: str | None
    rate_timestamp: str | None
    rate_source: str | None
    off_ramp_ref: str | None


@dataclass
class ReconciliationReport:
    """Auditor-facing summary + lines."""

    generated_at: str
    period_start: str
    period_end: str
    total_usdc_settled: str
    total_ngn_paid_out: str
    completed_payout_count: int
    pending_payout_count: int
    failed_retry_count: int
    held_usdc_count: int
    exchange_rates_used: list[dict[str, Any]] = field(default_factory=list)
    pending_items: list[dict[str, Any]] = field(default_factory=list)
    failed_items: list[dict[str, Any]] = field(default_factory=list)
    lines: list[ReconciliationLine] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, default=str)

    def to_csv(self) -> str:
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=[
                "transaction_id",
                "onchain_tx_hash",
                "usdc_amount",
                "usdc_confirmed_at",
                "provider_id",
                "payout_id",
                "payout_state",
                "ngn_amount",
                "exchange_rate",
                "rate_timestamp",
                "rate_source",
                "off_ramp_ref",
            ],
        )
        writer.writeheader()
        for line in self.lines:
            writer.writerow(asdict(line))
        return buf.getvalue()


class ReconciliationReportGenerator:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def generate(
        self,
        *,
        start: datetime,
        end: datetime,
    ) -> ReconciliationReport:
        if start.tzinfo is None:
            start = start.replace(tzinfo=UTC)
        if end.tzinfo is None:
            end = end.replace(tzinfo=UTC)

        # USDC settled in period
        tx_result = await self.session.execute(
            select(Transaction).where(
                and_(
                    Transaction.status == EntityStatus.COMPLETED,
                    Transaction.confirmed_at.is_not(None),
                    Transaction.confirmed_at >= start,
                    Transaction.confirmed_at <= end,
                )
            )
        )
        transactions = list(tx_result.scalars().all())
        total_usdc = sum((Decimal(t.amount) for t in transactions), Decimal("0"))

        # Payouts touching the period (created or completed in range)
        payout_result = await self.session.execute(
            select(NgnPayout)
            .where(
                and_(
                    NgnPayout.created_at >= start,
                    NgnPayout.created_at <= end,
                )
            )
            .options(selectinload(NgnPayout.sources))
        )
        payouts = list(payout_result.scalars().all())

        completed = [
            p for p in payouts if p.payout_state == NgnPayoutState.NGN_PAYOUT_COMPLETE.value
        ]
        pending = [
            p for p in payouts if p.payout_state == NgnPayoutState.NGN_PAYOUT_PENDING.value
        ]
        failed = [
            p
            for p in payouts
            if p.payout_state == NgnPayoutState.NGN_PAYOUT_FAILED_RETRY.value
        ]
        held = [
            p for p in payouts if p.payout_state == NgnPayoutState.SETTLED_USDC.value
        ]

        total_ngn = sum(
            (p.ngn_amount or Decimal("0") for p in completed),
            Decimal("0"),
        )

        rates: list[dict[str, Any]] = []
        seen_rates: set[str] = set()
        for p in completed:
            if p.exchange_rate is None:
                continue
            key = f"{p.exchange_rate}|{p.rate_source}|{p.rate_timestamp}"
            if key in seen_rates:
                continue
            seen_rates.add(key)
            rates.append(
                {
                    "rate_ngn_per_usdc": str(p.exchange_rate),
                    "rate_timestamp": p.rate_timestamp.isoformat()
                    if p.rate_timestamp
                    else None,
                    "rate_source": p.rate_source,
                    "payout_id": str(p.id),
                }
            )

        # Map transaction → payout for lines
        tx_to_sources: dict[str, list[NgnPayoutSource]] = {}
        if transactions:
            src_result = await self.session.execute(
                select(NgnPayoutSource)
                .where(
                    NgnPayoutSource.transaction_id.in_(
                        [str(t.id) for t in transactions]
                    )
                )
                .options(selectinload(NgnPayoutSource.payout))
            )
            for src in src_result.scalars().all():
                tx_to_sources.setdefault(src.transaction_id, []).append(src)

        lines: list[ReconciliationLine] = []
        for tx in transactions:
            sources = tx_to_sources.get(str(tx.id), [])
            if not sources:
                lines.append(
                    ReconciliationLine(
                        transaction_id=str(tx.id),
                        onchain_tx_hash=tx.onchain_tx_hash,
                        usdc_amount=str(tx.amount),
                        usdc_confirmed_at=tx.confirmed_at.isoformat()
                        if tx.confirmed_at
                        else None,
                        provider_id=str(tx.provider_id),
                        payout_id=None,
                        payout_state=tx.bridge_state,
                        ngn_amount=None,
                        exchange_rate=None,
                        rate_timestamp=None,
                        rate_source=None,
                        off_ramp_ref=None,
                    )
                )
                continue
            for src in sources:
                p = src.payout
                lines.append(
                    ReconciliationLine(
                        transaction_id=str(tx.id),
                        onchain_tx_hash=tx.onchain_tx_hash or src.onchain_tx_hash,
                        usdc_amount=str(src.usdc_amount),
                        usdc_confirmed_at=tx.confirmed_at.isoformat()
                        if tx.confirmed_at
                        else None,
                        provider_id=str(tx.provider_id),
                        payout_id=str(p.id) if p else None,
                        payout_state=p.payout_state if p else tx.bridge_state,
                        ngn_amount=str(p.ngn_amount) if p and p.ngn_amount is not None else None,
                        exchange_rate=str(p.exchange_rate)
                        if p and p.exchange_rate is not None
                        else None,
                        rate_timestamp=p.rate_timestamp.isoformat()
                        if p and p.rate_timestamp
                        else None,
                        rate_source=p.rate_source if p else None,
                        off_ramp_ref=p.off_ramp_ref if p else None,
                    )
                )

        def _payout_brief(p: NgnPayout) -> dict[str, Any]:
            return {
                "payout_id": str(p.id),
                "provider_id": str(p.provider_id),
                "usdc_amount": str(p.usdc_amount),
                "ngn_amount": str(p.ngn_amount) if p.ngn_amount is not None else None,
                "payout_state": p.payout_state,
                "retry_count": p.retry_count,
                "last_error": p.last_error,
                "next_retry_at": p.next_retry_at.isoformat() if p.next_retry_at else None,
                "source_transaction_ids": [s.transaction_id for s in p.sources],
                "off_ramp_ref": p.off_ramp_ref,
            }

        return ReconciliationReport(
            generated_at=datetime.now(UTC).isoformat(),
            period_start=start.isoformat(),
            period_end=end.isoformat(),
            total_usdc_settled=str(total_usdc),
            total_ngn_paid_out=str(total_ngn),
            completed_payout_count=len(completed),
            pending_payout_count=len(pending),
            failed_retry_count=len(failed),
            held_usdc_count=len(held),
            exchange_rates_used=rates,
            pending_items=[_payout_brief(p) for p in pending],
            failed_items=[_payout_brief(p) for p in failed],
            lines=lines,
            notes=[
                "USDC settlement is source of truth; NGN is optional conversion.",
                "Pending/failed NGN does not mean USDC is lost — see source_transaction_ids.",
                "Mock off-ramp results are labelled _mock in payout raw_result until a "
                "licensed partner is integrated.",
            ],
        )
