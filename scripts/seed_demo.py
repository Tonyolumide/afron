#!/usr/bin/env python3
"""Seed Afron with investor-demo data (idempotent).

Creates:
  • Demo agent (machine client)
  • 2–3 listed, compliance-cleared providers (FX, credit, market data)
  • Onboarding compliance checks (cleared)
  • Completed + failed transactions with realistic timings
  • One flagged pattern check (for compliance queue demo)
  • NGN payouts (complete + pending) linked to USDC txs
  • Recomputed reputation scores

Usage (API DB must be up; migrations applied):

  cd agent-compliance-bridge
  .\\.venv\\Scripts\\activate
  python scripts/seed_demo.py

Optional:
  set DATABASE_URL=postgresql+asyncpg://bridge:bridge@localhost:5432/agent_bridge
  python scripts/seed_demo.py --reset   # delete prior demo rows by slug prefix first
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

# Allow `python scripts/seed_demo.py` from repo root
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import delete, select

from app.core.enums import (
    ComplianceCheckType,
    ComplianceDecision,
    ComplianceState,
    EntityStatus,
    NgnPayoutState,
    ProviderCategory,
    SettlementPreference,
)
from app.core.security import generate_api_key, generate_hmac_secret, hash_api_key
from app.db.session import dispose_engine, init_engine, async_session_factory
from app.models.agent import Agent
from app.models.audit_log import AuditLog
from app.models.compliance_check import ComplianceCheck
from app.models.ngn_payout import NgnPayout, NgnPayoutSource
from app.models.provider import Provider
from app.models.transaction import Transaction
from app.services.directory.reputation import ReputationService

DEMO_PREFIX = "afron-demo"
SLUGS = {
    "fx": f"{DEMO_PREFIX}-lagos-fx",
    "credit": f"{DEMO_PREFIX}-credit-score",
    "market": f"{DEMO_PREFIX}-market-feed",
}
AGENT_NAME = f"{DEMO_PREFIX}-agent"


async def _reset_demo(session) -> None:
    """Remove previous demo entities (by slug / agent name)."""
    providers = (
        await session.execute(
            select(Provider).where(Provider.slug.in_(list(SLUGS.values())))
        )
    ).scalars().all()
    provider_ids = [str(p.id) for p in providers]

    agent = (
        await session.execute(select(Agent).where(Agent.name == AGENT_NAME))
    ).scalar_one_or_none()
    agent_ids = [str(agent.id)] if agent else []

    if provider_ids:
        # Payouts + sources for these providers
        payouts = (
            await session.execute(
                select(NgnPayout).where(NgnPayout.provider_id.in_(provider_ids))
            )
        ).scalars().all()
        payout_ids = [str(p.id) for p in payouts]
        if payout_ids:
            await session.execute(
                delete(NgnPayoutSource).where(NgnPayoutSource.payout_id.in_(payout_ids))
            )
            await session.execute(delete(NgnPayout).where(NgnPayout.id.in_(payout_ids)))

        await session.execute(
            delete(ComplianceCheck).where(ComplianceCheck.provider_id.in_(provider_ids))
        )
        await session.execute(
            delete(Transaction).where(Transaction.provider_id.in_(provider_ids))
        )
        await session.execute(delete(Provider).where(Provider.id.in_(provider_ids)))

    if agent_ids:
        await session.execute(
            delete(ComplianceCheck).where(ComplianceCheck.agent_id.in_(agent_ids))
        )
        await session.execute(
            delete(Transaction).where(Transaction.agent_id.in_(agent_ids))
        )
        await session.execute(delete(Agent).where(Agent.id.in_(agent_ids)))

    await session.execute(
        delete(AuditLog).where(AuditLog.event_type.like("demo.%"))
    )
    await session.flush()


async def _get_or_create_agent(session) -> tuple[Agent, str | None]:
    existing = (
        await session.execute(select(Agent).where(Agent.name == AGENT_NAME))
    ).scalar_one_or_none()
    if existing:
        return existing, None

    raw_key = generate_api_key()
    agent = Agent(
        name=AGENT_NAME,
        principal_ref="demo-principal-org",
        api_key_hash=hash_api_key(raw_key),
        hmac_secret=generate_hmac_secret(),
        is_active=True,
        status=EntityStatus.COMPLETED,
        description="Demo agent for Afron investor walkthrough",
    )
    session.add(agent)
    await session.flush()
    return agent, raw_key


async def _get_or_create_provider(
    session,
    *,
    slug: str,
    name: str,
    category: str,
    price: Decimal,
    preference: str,
    summary: str,
    resource_url: str,
) -> Provider:
    existing = (
        await session.execute(select(Provider).where(Provider.slug == slug))
    ).scalar_one_or_none()
    if existing:
        return existing

    now = datetime.now(UTC)
    p = Provider(
        name=name,
        slug=slug,
        description=summary,
        listing_summary=summary,
        legal_name=f"{name} Ltd",
        jurisdiction="NG",
        business_registration_ref=f"RC-DEMO-{slug[-6:].upper()}",
        compliance_state=ComplianceState.CLEARED.value,
        compliance_cleared_at=now - timedelta(days=14),
        settlement_preference=preference,
        ngn_destination_ref=f"vault:demo-{slug}",
        ngn_account_name=name,
        category=category,
        price_usdc_per_call=price,
        resource_url=resource_url,
        is_listed=True,
        status=EntityStatus.COMPLETED,
        reputation_score=0,
    )
    session.add(p)
    await session.flush()
    return p


async def _onboarding_check(session, provider: Provider) -> ComplianceCheck:
    existing = (
        await session.execute(
            select(ComplianceCheck)
            .where(ComplianceCheck.provider_id == str(provider.id))
            .where(ComplianceCheck.check_type == ComplianceCheckType.PROVIDER_ONBOARDING.value)
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing:
        return existing

    check = ComplianceCheck(
        provider_id=str(provider.id),
        check_type=ComplianceCheckType.PROVIDER_ONBOARDING.value,
        compliance_state=ComplianceState.CLEARED.value,
        decision=ComplianceDecision.PASS.value,
        policy_version="demo-seed-v1",
        screening_provider="mock_identity+mock_sanctions",
        provider_ref=f"DEMO-ONB-{uuid4().hex[:8]}",
        reasons="Demo seed: identity + sanctions cleared (mock providers only).",
        raw_result=json.dumps({"_demo": True, "_mock": True, "mode": "pass"}),
        risk_score=5,
        blocks_settlement=True,
        status=EntityStatus.COMPLETED,
        reviewed_by="operator:demo-seed",
        reviewed_at=datetime.now(UTC) - timedelta(days=14),
        review_notes="Auto-seeded for investor demo",
    )
    session.add(check)
    await session.flush()
    return check


def _tx(
    *,
    agent_id: str,
    provider_id: str,
    amount: Decimal,
    status: EntityStatus,
    bridge_state: str | None,
    offset_minutes: int,
    latency_ms: int,
    onchain_suffix: str,
) -> Transaction:
    confirmed = datetime.now(UTC) - timedelta(minutes=offset_minutes)
    request = confirmed - timedelta(milliseconds=latency_ms)
    payment = request + timedelta(milliseconds=max(latency_ms // 3, 50))
    return Transaction(
        agent_id=agent_id,
        provider_id=provider_id,
        idempotency_key=f"demo-{provider_id[:8]}-{onchain_suffix}-{offset_minutes}",
        amount=amount,
        currency="USDC",
        network="eip155:84532",
        status=status,
        direction="server",
        bridge_state=bridge_state,
        onchain_tx_hash=f"0xdemo{onchain_suffix}{uuid4().hex[:24]}",
        x402_payment_ref=f"x402-demo-{onchain_suffix}",
        request_at=request,
        payment_at=payment,
        confirmed_at=confirmed if status == EntityStatus.COMPLETED else None,
        settlement_error=None if status == EntityStatus.COMPLETED else "demo_failed_settlement",
        metadata_json=json.dumps({"_demo": True, "seed": "afron"}),
        payload_hash=None,  # set after flush if needed for uniqueness
    )


async def seed(*, reset: bool) -> dict:
    from app.core.config import get_settings
    from app.db.base import Base
    import app.models  # noqa: F401 — register metadata

    get_settings.cache_clear()
    settings = get_settings()
    engine = init_engine(settings)

    # Ensure tables exist (migrations preferred in prod; create_all helps local SQLite demos)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_session_factory()
    raw_api_key: str | None = None

    async with factory() as session:
        if reset:
            await _reset_demo(session)
            await session.commit()

        agent, raw_api_key = await _get_or_create_agent(session)

        fx = await _get_or_create_provider(
            session,
            slug=SLUGS["fx"],
            name="Lagos FX Oracle",
            category=ProviderCategory.FX_DATA.value,
            price=Decimal("0.001"),
            preference=SettlementPreference.AUTO_CONVERT_NGN.value,
            summary="Low-latency USD/NGN mid rates for agent trading desks.",
            resource_url="/api/v1/x402/resources/premium-data",
        )
        credit = await _get_or_create_provider(
            session,
            slug=SLUGS["credit"],
            name="CreditScore NG",
            category=ProviderCategory.CREDIT_SCORING.value,
            price=Decimal("0.015"),
            preference=SettlementPreference.HOLD_USDC.value,
            summary="Consumer credit signals for lending agents (API).",
            resource_url="https://api.example.ng/v1/score",
        )
        market = await _get_or_create_provider(
            session,
            slug=SLUGS["market"],
            name="Naija Market Feed",
            category=ProviderCategory.MARKET_DATA.value,
            price=Decimal("0.002"),
            preference=SettlementPreference.AUTO_CONVERT_NGN.value,
            summary="Equities and commodity snapshots for Africa-focused agents.",
            resource_url="https://api.example.ng/v1/markets",
        )

        for p in (fx, credit, market):
            await _onboarding_check(session, p)

        # Skip re-creating txs if already seeded (detect by idempotency prefix + agent)
        existing_tx = (
            await session.execute(
                select(Transaction)
                .where(Transaction.agent_id == str(agent.id))
                .where(Transaction.idempotency_key.like("demo-%"))
                .limit(1)
            )
        ).scalar_one_or_none()

        txs: list[Transaction] = []
        if existing_tx is None:
            # FX: several successful, one failed
            for i, lat in enumerate([420, 510, 380, 890, 450, 600]):
                t = _tx(
                    agent_id=str(agent.id),
                    provider_id=str(fx.id),
                    amount=Decimal("0.001"),
                    status=EntityStatus.COMPLETED,
                    bridge_state=NgnPayoutState.NGN_PAYOUT_COMPLETE.value
                    if i < 4
                    else NgnPayoutState.SETTLED_USDC.value,
                    offset_minutes=60 * (i + 1),
                    latency_ms=lat,
                    onchain_suffix=f"fx{i}",
                )
                t.payload_hash = f"demo_ph_fx_{i}_{uuid4().hex[:16]}"
                session.add(t)
                txs.append(t)

            t_fail = _tx(
                agent_id=str(agent.id),
                provider_id=str(fx.id),
                amount=Decimal("0.001"),
                status=EntityStatus.FAILED,
                bridge_state=None,
                offset_minutes=30,
                latency_ms=1200,
                onchain_suffix="fxfail",
            )
            t_fail.payload_hash = f"demo_ph_fx_fail_{uuid4().hex[:16]}"
            session.add(t_fail)
            txs.append(t_fail)

            # Credit: slower, hold USDC
            for i, lat in enumerate([1800, 2100, 1500]):
                t = _tx(
                    agent_id=str(agent.id),
                    provider_id=str(credit.id),
                    amount=Decimal("0.015"),
                    status=EntityStatus.COMPLETED,
                    bridge_state=NgnPayoutState.SETTLED_USDC.value,
                    offset_minutes=90 + i * 20,
                    latency_ms=lat,
                    onchain_suffix=f"cr{i}",
                )
                t.payload_hash = f"demo_ph_cr_{i}_{uuid4().hex[:16]}"
                session.add(t)
                txs.append(t)

            # Market: mix complete + pending NGN
            for i, lat in enumerate([700, 650]):
                t = _tx(
                    agent_id=str(agent.id),
                    provider_id=str(market.id),
                    amount=Decimal("0.002"),
                    status=EntityStatus.COMPLETED,
                    bridge_state=NgnPayoutState.NGN_PAYOUT_PENDING.value
                    if i == 1
                    else NgnPayoutState.NGN_PAYOUT_COMPLETE.value,
                    offset_minutes=40 + i * 15,
                    latency_ms=lat,
                    onchain_suffix=f"mk{i}",
                )
                t.payload_hash = f"demo_ph_mk_{i}_{uuid4().hex[:16]}"
                session.add(t)
                txs.append(t)

            await session.flush()

            # NGN payouts for FX completed bridge txs
            rate = Decimal("1600.00")
            for t in txs:
                if t.provider_id != str(fx.id):
                    continue
                if t.status != EntityStatus.COMPLETED:
                    continue
                if t.bridge_state not in {
                    NgnPayoutState.NGN_PAYOUT_COMPLETE.value,
                    NgnPayoutState.NGN_PAYOUT_PENDING.value,
                }:
                    continue
                complete = t.bridge_state == NgnPayoutState.NGN_PAYOUT_COMPLETE.value
                ngn = (t.amount * rate).quantize(Decimal("0.01"))
                payout = NgnPayout(
                    provider_id=str(fx.id),
                    payout_state=t.bridge_state,
                    usdc_amount=t.amount,
                    ngn_amount=ngn if complete else None,
                    exchange_rate=rate if complete else None,
                    rate_timestamp=t.confirmed_at if complete else None,
                    rate_source="mock_fx_oracle",
                    off_ramp_provider="mock_offramp",
                    off_ramp_ref=f"MOCK-NGN-DEMO-{uuid4().hex[:8].upper()}",
                    destination_ref=fx.ngn_destination_ref,
                    retry_count=0,
                    max_retries=5,
                    initiated_at=t.confirmed_at,
                    completed_at=t.confirmed_at + timedelta(seconds=2) if complete else None,
                    status=EntityStatus.COMPLETED if complete else EntityStatus.PENDING,
                    notes="Demo seed payout",
                    raw_result=json.dumps({"_demo": True, "_mock": True}),
                )
                session.add(payout)
                await session.flush()
                session.add(
                    NgnPayoutSource(
                        payout_id=str(payout.id),
                        transaction_id=str(t.id),
                        usdc_amount=t.amount,
                        onchain_tx_hash=t.onchain_tx_hash,
                    )
                )

            # Market pending payout
            for t in txs:
                if t.provider_id != str(market.id):
                    continue
                if t.bridge_state != NgnPayoutState.NGN_PAYOUT_PENDING.value:
                    continue
                payout = NgnPayout(
                    provider_id=str(market.id),
                    payout_state=NgnPayoutState.NGN_PAYOUT_PENDING.value,
                    usdc_amount=t.amount,
                    off_ramp_provider="mock_offramp",
                    off_ramp_ref=f"MOCK-NGN-PEND-{uuid4().hex[:8].upper()}",
                    destination_ref=market.ngn_destination_ref,
                    initiated_at=t.confirmed_at,
                    status=EntityStatus.PENDING,
                    notes="Demo: off-ramp delayed — USDC still linked",
                    raw_result=json.dumps({"_demo": True, "mode": "delayed"}),
                )
                session.add(payout)
                await session.flush()
                session.add(
                    NgnPayoutSource(
                        payout_id=str(payout.id),
                        transaction_id=str(t.id),
                        usdc_amount=t.amount,
                        onchain_tx_hash=t.onchain_tx_hash,
                    )
                )

            # Flagged pattern check for compliance queue
            pattern = ComplianceCheck(
                agent_id=str(agent.id),
                provider_id=str(fx.id),
                transaction_id=str(txs[0].id) if txs else None,
                check_type=ComplianceCheckType.TRANSACTION_PATTERN.value,
                compliance_state=ComplianceState.FLAGGED.value,
                decision=ComplianceDecision.REVIEW.value,
                policy_version="demo-seed-v1",
                screening_provider="internal_pattern_engine",
                provider_ref=f"pattern-demo-{uuid4().hex[:8]}",
                reasons=(
                    "Demo seed: elevated volume toward newly active FX endpoint — "
                    "queued for human review (does not block settlement hot path)."
                ),
                raw_result=json.dumps(
                    {
                        "_demo": True,
                        "signals": [{"code": "demo_volume_spike", "score_delta": 45}],
                        "score": 45,
                    }
                ),
                risk_score=45,
                blocks_settlement=False,
                status=EntityStatus.FLAGGED,
            )
            session.add(pattern)

        session.add(
            AuditLog(
                event_type="demo.seed_completed",
                actor="system:seed_demo",
                subject_type="seed",
                subject_id=DEMO_PREFIX,
                payload=json.dumps(
                    {
                        "agent": AGENT_NAME,
                        "providers": list(SLUGS.values()),
                        "reset": reset,
                    }
                ),
                status=EntityStatus.COMPLETED,
            )
        )

        # Reputation from real history
        rep = ReputationService(session)
        await rep.recompute_all()
        await session.commit()

        # Reload counts for summary
        providers = (
            await session.execute(
                select(Provider).where(Provider.slug.in_(list(SLUGS.values())))
            )
        ).scalars().all()
        tx_count = (
            await session.execute(
                select(Transaction).where(Transaction.agent_id == str(agent.id))
            )
        ).scalars().all()

        summary = {
            "agent_id": str(agent.id),
            "agent_name": agent.name,
            "api_key_once": raw_api_key,
            "providers": [
                {
                    "id": str(p.id),
                    "slug": p.slug,
                    "name": p.name,
                    "reputation": p.reputation_score,
                    "compliance": p.compliance_state,
                    "listed": p.is_listed,
                }
                for p in providers
            ],
            "transactions": len(tx_count),
            "dashboard_login": "POST /api/v1/auth/dashboard/login with any email",
            "landing_stats": "GET /api/v1/public/stats",
            "directory": "GET /api/v1/directory/providers",
        }

    await dispose_engine()
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Afron demo data")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete previous demo rows before seeding",
    )
    args = parser.parse_args()
    summary = asyncio.run(seed(reset=args.reset))

    print()
    print("=" * 60)
    print("  Afron demo seed complete")
    print("=" * 60)
    print(f"  Agent:        {summary['agent_name']} ({summary['agent_id']})")
    if summary.get("api_key_once"):
        print(f"  Agent API key (shown once): {summary['api_key_once']}")
    print(f"  Transactions: {summary['transactions']}")
    print("  Providers:")
    for p in summary["providers"]:
        print(
            f"    - {p['name']} [{p['slug']}] "
            f"rep={p['reputation']} compliance={p['compliance']} listed={p['listed']}"
        )
    print()
    print("  Demo walkthrough:")
    print("    1. uvicorn app.main:app --reload")
    print("    2. cd frontend && npm run dev")
    print("    3. Landing  → http://localhost:5173  (live stats)")
    print("    4. Login    → any email @ /login")
    print("    5. Console  → providers, transaction trail, compliance queue")
    print("=" * 60)
    print()


if __name__ == "__main__":
    main()
