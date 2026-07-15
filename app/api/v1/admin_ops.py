"""Partner/ops dashboard APIs: providers list, transaction trail.

Authenticated via dashboard JWT. Surfaces real Transaction, ComplianceCheck,
and NgnPayout rows — no mock payloads.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.dependencies import CurrentDashboardUserDep, DbSessionDep
from app.core.enums import EntityStatus
from app.models.compliance_check import ComplianceCheck
from app.models.ngn_payout import NgnPayout, NgnPayoutSource
from app.models.provider import Provider
from app.models.transaction import Transaction

router = APIRouter(prefix="/admin/ops", tags=["admin-ops"])


class ProviderSummary(BaseModel):
    id: str
    name: str
    slug: str
    category: str
    description: str | None
    listing_summary: str | None
    is_listed: bool
    price_usdc_per_call: str | None
    resource_url: str | None
    compliance_state: str
    reputation_score: int
    success_rate: str | None
    avg_response_ms: int | None
    total_transactions: int
    completed_transactions: int
    failed_transactions: int
    settlement_preference: str
    ngn_destination_ref: str | None
    jurisdiction: str | None
    created_at: datetime | None = None


class TransactionSummary(BaseModel):
    id: str
    agent_id: str
    provider_id: str
    amount: str
    currency: str
    network: str | None
    status: str
    direction: str | None
    bridge_state: str | None
    onchain_tx_hash: str | None
    request_at: datetime | None
    payment_at: datetime | None
    confirmed_at: datetime | None
    settlement_error: str | None
    created_at: datetime | None = None


class ComplianceTrailItem(BaseModel):
    id: str
    check_type: str
    compliance_state: str
    decision: str | None
    risk_score: int | None
    blocks_settlement: bool
    reasons: str | None
    created_at: datetime | None = None
    reviewed_by: str | None = None
    review_notes: str | None = None


class PayoutTrailItem(BaseModel):
    id: str
    payout_state: str
    usdc_amount: str
    ngn_amount: str | None
    exchange_rate: str | None
    rate_timestamp: datetime | None
    off_ramp_ref: str | None
    last_error: str | None
    retry_count: int
    completed_at: datetime | None


class TransactionDetail(BaseModel):
    """Full trust trail: x402 settlement → compliance → bridge."""

    transaction: TransactionSummary
    provider: ProviderSummary | None
    compliance_checks: list[ComplianceTrailItem]
    ngn_payouts: list[PayoutTrailItem]
    trail: list[dict[str, Any]] = Field(
        description="Ordered narrative steps for UI timeline"
    )


def _provider_summary(p: Provider) -> ProviderSummary:
    return ProviderSummary(
        id=str(p.id),
        name=p.name,
        slug=p.slug,
        category=p.category,
        description=p.description,
        listing_summary=p.listing_summary,
        is_listed=p.is_listed,
        price_usdc_per_call=str(p.price_usdc_per_call)
        if p.price_usdc_per_call is not None
        else None,
        resource_url=p.resource_url,
        compliance_state=p.compliance_state,
        reputation_score=p.reputation_score,
        success_rate=str(p.success_rate) if p.success_rate is not None else None,
        avg_response_ms=p.avg_response_ms,
        total_transactions=p.total_transactions,
        completed_transactions=p.completed_transactions,
        failed_transactions=p.failed_transactions,
        settlement_preference=p.settlement_preference,
        ngn_destination_ref=p.ngn_destination_ref,
        jurisdiction=p.jurisdiction,
        created_at=p.created_at,
    )


def _tx_summary(t: Transaction) -> TransactionSummary:
    return TransactionSummary(
        id=str(t.id),
        agent_id=str(t.agent_id),
        provider_id=str(t.provider_id),
        amount=str(t.amount),
        currency=t.currency,
        network=t.network,
        status=t.status.value if hasattr(t.status, "value") else str(t.status),
        direction=t.direction,
        bridge_state=t.bridge_state,
        onchain_tx_hash=t.onchain_tx_hash,
        request_at=t.request_at,
        payment_at=t.payment_at,
        confirmed_at=t.confirmed_at,
        settlement_error=t.settlement_error,
        created_at=t.created_at,
    )


@router.get("/providers", response_model=list[ProviderSummary])
async def list_all_providers(
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    limit: int = Query(default=100, le=500),
) -> list[ProviderSummary]:
    result = await db.execute(
        select(Provider).order_by(Provider.name.asc()).limit(limit)
    )
    return [_provider_summary(p) for p in result.scalars().all()]


@router.get("/providers/{provider_id}", response_model=ProviderSummary)
async def get_provider(
    provider_id: str,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
) -> ProviderSummary:
    p = (
        await db.execute(select(Provider).where(Provider.id == provider_id))
    ).scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Provider not found")
    return _provider_summary(p)


@router.get("/providers/{provider_id}/transactions", response_model=list[TransactionSummary])
async def list_provider_transactions(
    provider_id: str,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    limit: int = Query(default=50, le=200),
) -> list[TransactionSummary]:
    result = await db.execute(
        select(Transaction)
        .where(Transaction.provider_id == provider_id)
        .order_by(Transaction.created_at.desc())
        .limit(limit)
    )
    return [_tx_summary(t) for t in result.scalars().all()]


@router.get("/transactions", response_model=list[TransactionSummary])
async def list_transactions(
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    provider_id: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, le=200),
) -> list[TransactionSummary]:
    q = select(Transaction).order_by(Transaction.created_at.desc()).limit(limit)
    if provider_id:
        q = q.where(Transaction.provider_id == provider_id)
    if status_filter:
        q = q.where(Transaction.status == status_filter)
    result = await db.execute(q)
    return [_tx_summary(t) for t in result.scalars().all()]


@router.get("/transactions/{transaction_id}", response_model=TransactionDetail)
async def get_transaction_trail(
    transaction_id: str,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
) -> TransactionDetail:
    """Drill-down: x402 settlement → compliance → NGN bridge status."""
    tx = (
        await db.execute(
            select(Transaction)
            .where(Transaction.id == transaction_id)
            .options(selectinload(Transaction.compliance_checks))
        )
    ).scalar_one_or_none()
    if tx is None:
        raise HTTPException(status_code=404, detail="Transaction not found")

    provider = (
        await db.execute(select(Provider).where(Provider.id == tx.provider_id))
    ).scalar_one_or_none()

    checks = (
        await db.execute(
            select(ComplianceCheck)
            .where(ComplianceCheck.transaction_id == str(tx.id))
            .order_by(ComplianceCheck.created_at.asc())
        )
    ).scalars().all()
    # Also include provider onboarding checks for context
    provider_checks: list[ComplianceCheck] = []
    if provider:
        provider_checks = list(
            (
                await db.execute(
                    select(ComplianceCheck)
                    .where(ComplianceCheck.provider_id == str(provider.id))
                    .where(ComplianceCheck.check_type == "provider_onboarding")
                    .order_by(ComplianceCheck.created_at.desc())
                    .limit(3)
                )
            ).scalars().all()
        )

    sources = (
        await db.execute(
            select(NgnPayoutSource)
            .where(NgnPayoutSource.transaction_id == str(tx.id))
            .options(selectinload(NgnPayoutSource.payout))
        )
    ).scalars().all()
    payouts = [s.payout for s in sources if s.payout is not None]

    compliance_items = [
        ComplianceTrailItem(
            id=str(c.id),
            check_type=c.check_type,
            compliance_state=c.compliance_state,
            decision=c.decision,
            risk_score=c.risk_score,
            blocks_settlement=c.blocks_settlement,
            reasons=c.reasons,
            created_at=c.created_at,
            reviewed_by=c.reviewed_by,
            review_notes=c.review_notes,
        )
        for c in list(checks) + provider_checks
    ]

    payout_items = [
        PayoutTrailItem(
            id=str(p.id),
            payout_state=p.payout_state,
            usdc_amount=str(p.usdc_amount),
            ngn_amount=str(p.ngn_amount) if p.ngn_amount is not None else None,
            exchange_rate=str(p.exchange_rate) if p.exchange_rate is not None else None,
            rate_timestamp=p.rate_timestamp,
            off_ramp_ref=p.off_ramp_ref,
            last_error=p.last_error,
            retry_count=p.retry_count,
            completed_at=p.completed_at,
        )
        for p in payouts
    ]

    # Narrative timeline for UI
    trail: list[dict[str, Any]] = []
    trail.append(
        {
            "step": "created",
            "label": "Payment intent created",
            "at": tx.created_at.isoformat() if tx.created_at else None,
            "status": "done",
            "detail": f"{tx.amount} {tx.currency}",
        }
    )
    if tx.request_at:
        trail.append(
            {
                "step": "request",
                "label": "Settlement request",
                "at": tx.request_at.isoformat(),
                "status": "done",
            }
        )
    if tx.payment_at:
        trail.append(
            {
                "step": "payment",
                "label": "x402 payment signed / submitted",
                "at": tx.payment_at.isoformat(),
                "status": "done",
            }
        )
    tx_status = tx.status.value if hasattr(tx.status, "value") else str(tx.status)
    trail.append(
        {
            "step": "settlement",
            "label": "x402 USDC settlement",
            "at": tx.confirmed_at.isoformat() if tx.confirmed_at else None,
            "status": "done" if tx_status == EntityStatus.COMPLETED.value else tx_status,
            "detail": tx.onchain_tx_hash or tx.settlement_error,
        }
    )
    for c in compliance_items:
        trail.append(
            {
                "step": "compliance",
                "label": f"Compliance: {c.check_type}",
                "at": c.created_at.isoformat() if c.created_at else None,
                "status": c.compliance_state,
                "detail": c.decision,
            }
        )
    if tx.bridge_state:
        trail.append(
            {
                "step": "bridge",
                "label": "NGN bridge",
                "at": None,
                "status": tx.bridge_state,
                "detail": payout_items[0].off_ramp_ref if payout_items else None,
            }
        )
    for p in payout_items:
        trail.append(
            {
                "step": "ngn_payout",
                "label": "NGN payout",
                "at": p.completed_at.isoformat() if p.completed_at else None,
                "status": p.payout_state,
                "detail": (
                    f"{p.ngn_amount} NGN @ {p.exchange_rate}"
                    if p.ngn_amount
                    else p.last_error
                ),
            }
        )

    return TransactionDetail(
        transaction=_tx_summary(tx),
        provider=_provider_summary(provider) if provider else None,
        compliance_checks=compliance_items,
        ngn_payouts=payout_items,
        trail=trail,
    )
