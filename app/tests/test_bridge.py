"""NGN bridge tests — mock off-ramp only, no real NGN movement."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.enums import (
    ComplianceState,
    EntityStatus,
    NgnPayoutState,
    SettlementPreference,
)
from app.core.security import (
    create_access_token,
    generate_api_key,
    generate_hmac_secret,
    hash_api_key,
)
from app.db.session import get_db_session
from app.main import create_app
from app.models.agent import Agent
from app.models.audit_log import AuditLog
from app.models.ngn_payout import NgnPayout, NgnPayoutSource
from app.models.provider import Provider
from app.models.transaction import Transaction
from app.services.bridge.offramp.mock import MockOffRampProvider
from app.services.bridge.report import ReconciliationReportGenerator
from app.services.bridge.service import BridgeService
from app.services.bridge.state_machine import (
    InvalidNgnPayoutTransition,
    NgnPayoutStateMachine,
)


@pytest_asyncio.fixture
async def seeded(db_session: AsyncSession) -> dict:
    agent = Agent(
        name="bridge-agent",
        api_key_hash=hash_api_key(generate_api_key()),
        hmac_secret=generate_hmac_secret(),
        is_active=True,
        status=EntityStatus.COMPLETED,
    )
    provider = Provider(
        name="Bridge Provider NG",
        slug="bridge-provider-ng",
        legal_name="Bridge Provider Ltd",
        jurisdiction="NG",
        compliance_state=ComplianceState.CLEARED.value,
        settlement_preference=SettlementPreference.HOLD_USDC.value,
        status=EntityStatus.COMPLETED,
    )
    db_session.add_all([agent, provider])
    await db_session.commit()
    await db_session.refresh(agent)
    await db_session.refresh(provider)
    return {"agent": agent, "provider": provider}


async def _completed_tx(
    session: AsyncSession,
    *,
    agent_id: str,
    provider_id: str,
    amount: str = "1.50",
    onchain: str = "0xabc123",
) -> Transaction:
    tx = Transaction(
        agent_id=agent_id,
        provider_id=provider_id,
        idempotency_key=f"idem-{amount}-{onchain}",
        amount=Decimal(amount),
        currency="USDC",
        network="eip155:84532",
        onchain_tx_hash=onchain,
        confirmed_at=datetime.now(UTC),
        status=EntityStatus.COMPLETED,
        direction="server",
    )
    session.add(tx)
    await session.commit()
    await session.refresh(tx)
    return tx


@pytest.fixture
def jwt_headers() -> dict[str, str]:
    get_settings.cache_clear()
    token = create_access_token(
        "bridge.ops@example.com",
        get_settings(),
        extra_claims={"role": "ops"},
    )
    return {"Authorization": f"Bearer {token}"}


# --- State machine ---


def test_payout_state_machine_happy_path() -> None:
    s = NgnPayoutStateMachine.transition(
        NgnPayoutState.SETTLED_USDC,
        NgnPayoutState.NGN_PAYOUT_PENDING,
        reason="submit",
        actor="system",
    )
    s = NgnPayoutStateMachine.transition(
        s, NgnPayoutState.NGN_PAYOUT_COMPLETE, reason="ok", actor="system"
    )
    assert s == NgnPayoutState.NGN_PAYOUT_COMPLETE


def test_payout_failed_retry_loop() -> None:
    NgnPayoutStateMachine.transition(
        NgnPayoutState.SETTLED_USDC,
        NgnPayoutState.NGN_PAYOUT_PENDING,
        reason="s",
        actor="system",
    )
    NgnPayoutStateMachine.transition(
        NgnPayoutState.NGN_PAYOUT_PENDING,
        NgnPayoutState.NGN_PAYOUT_FAILED_RETRY,
        reason="fail",
        actor="system",
    )
    again = NgnPayoutStateMachine.transition(
        NgnPayoutState.NGN_PAYOUT_FAILED_RETRY,
        NgnPayoutState.NGN_PAYOUT_PENDING,
        reason="retry",
        actor="system",
    )
    assert again == NgnPayoutState.NGN_PAYOUT_PENDING


def test_payout_illegal_transition() -> None:
    with pytest.raises(InvalidNgnPayoutTransition):
        NgnPayoutStateMachine.transition(
            NgnPayoutState.NGN_PAYOUT_COMPLETE,
            NgnPayoutState.NGN_PAYOUT_PENDING,
            reason="nope",
            actor="system",
        )


# --- Hold USDC ---


@pytest.mark.asyncio
async def test_hold_usdc_leaves_settled(
    db_session: AsyncSession, seeded: dict
) -> None:
    provider = seeded["provider"]
    provider.settlement_preference = SettlementPreference.HOLD_USDC.value
    await db_session.commit()

    tx = await _completed_tx(
        db_session,
        agent_id=str(seeded["agent"].id),
        provider_id=str(provider.id),
    )
    svc = BridgeService(db_session, get_settings())
    payout = await svc.on_usdc_settled(tx, actor="system")
    await db_session.commit()

    assert payout is not None
    assert payout.payout_state == NgnPayoutState.SETTLED_USDC.value
    assert len(payout.sources) == 1
    assert payout.sources[0].transaction_id == str(tx.id)
    assert payout.sources[0].onchain_tx_hash == tx.onchain_tx_hash
    await db_session.refresh(tx)
    assert tx.bridge_state == NgnPayoutState.SETTLED_USDC.value

    # Idempotent second call
    payout2 = await svc.on_usdc_settled(tx, actor="system")
    assert str(payout2.id) == str(payout.id)


# --- Auto convert success ---


@pytest.mark.asyncio
async def test_auto_convert_completes(
    db_session: AsyncSession, seeded: dict
) -> None:
    provider = seeded["provider"]
    provider.settlement_preference = SettlementPreference.AUTO_CONVERT_NGN.value
    provider.ngn_destination_ref = "vault:acct-demo-001"
    provider.ngn_account_name = "Bridge Provider Ltd"
    await db_session.commit()

    tx = await _completed_tx(
        db_session,
        agent_id=str(seeded["agent"].id),
        provider_id=str(provider.id),
        amount="2.00",
        onchain="0xdef456",
    )
    offramp = MockOffRampProvider(mode="success", rate_ngn_per_usdc=Decimal("1600"))
    svc = BridgeService(db_session, get_settings(), off_ramp=offramp)
    payout = await svc.on_usdc_settled(tx, actor="system")
    await db_session.commit()
    await db_session.refresh(payout)
    await db_session.refresh(tx)

    assert payout.payout_state == NgnPayoutState.NGN_PAYOUT_COMPLETE.value
    assert payout.ngn_amount == Decimal("3200.00")
    assert payout.exchange_rate == Decimal("1600")
    assert payout.rate_timestamp is not None
    assert payout.rate_source == "mock_fx_oracle"
    assert payout.off_ramp_ref is not None
    assert payout.completed_at is not None
    assert tx.bridge_state == NgnPayoutState.NGN_PAYOUT_COMPLETE.value

    raw = payout.raw_result or ""
    assert "_mock" in raw

    sources = (
        await db_session.execute(
            select(NgnPayoutSource).where(NgnPayoutSource.payout_id == str(payout.id))
        )
    ).scalars().all()
    assert len(sources) == 1
    assert sources[0].usdc_amount == Decimal("2.00")


# --- Failure + retry ---


@pytest.mark.asyncio
async def test_offramp_fail_then_retry(
    db_session: AsyncSession, seeded: dict
) -> None:
    provider = seeded["provider"]
    provider.settlement_preference = SettlementPreference.AUTO_CONVERT_NGN.value
    provider.ngn_destination_ref = "vault:FAIL-dest"  # mock force fail
    await db_session.commit()

    tx = await _completed_tx(
        db_session,
        agent_id=str(seeded["agent"].id),
        provider_id=str(provider.id),
        amount="1.00",
        onchain="0xfail01",
    )
    svc = BridgeService(
        db_session,
        get_settings(),
        off_ramp=MockOffRampProvider(mode="success"),  # FAIL in dest still wins
    )
    payout = await svc.on_usdc_settled(tx, actor="system")
    await db_session.commit()
    await db_session.refresh(payout)
    await db_session.refresh(tx)

    assert payout.payout_state == NgnPayoutState.NGN_PAYOUT_FAILED_RETRY.value
    assert payout.retry_count >= 1
    assert payout.next_retry_at is not None
    assert payout.last_error is not None
    # USDC still linked — not lost
    assert payout.sources[0].transaction_id == str(tx.id)
    assert tx.bridge_state == NgnPayoutState.NGN_PAYOUT_FAILED_RETRY.value

    # Fix destination and retry
    provider.ngn_destination_ref = "vault:good-dest"
    payout.destination_ref = "vault:good-dest"
    await db_session.commit()

    payout = await svc.retry_payout(str(payout.id), actor="operator:test")
    await db_session.commit()
    await db_session.refresh(payout)

    assert payout.payout_state == NgnPayoutState.NGN_PAYOUT_COMPLETE.value
    assert payout.ngn_amount == Decimal("1600.00")

    audits = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.subject_id == str(payout.id))
        )
    ).scalars().all()
    assert any("state_transition" in a.event_type for a in audits)


# --- Reconciliation report ---


@pytest.mark.asyncio
async def test_reconciliation_report(
    db_session: AsyncSession, seeded: dict
) -> None:
    provider = seeded["provider"]
    provider.settlement_preference = SettlementPreference.AUTO_CONVERT_NGN.value
    provider.ngn_destination_ref = "vault:recon-1"
    await db_session.commit()

    tx = await _completed_tx(
        db_session,
        agent_id=str(seeded["agent"].id),
        provider_id=str(provider.id),
        amount="3.00",
        onchain="0xrecon",
    )
    svc = BridgeService(db_session, get_settings())
    await svc.on_usdc_settled(tx, actor="system")
    await db_session.commit()

    start = datetime.now(UTC) - timedelta(hours=1)
    end = datetime.now(UTC) + timedelta(hours=1)
    report = await ReconciliationReportGenerator(db_session).generate(
        start=start, end=end
    )

    assert Decimal(report.total_usdc_settled) >= Decimal("3.00")
    assert Decimal(report.total_ngn_paid_out) >= Decimal("4800.00")
    assert report.completed_payout_count >= 1
    assert len(report.lines) >= 1
    assert report.exchange_rates_used
    assert report.to_csv().startswith("transaction_id")
    assert "total_usdc_settled" in report.to_json()


# --- Admin API ---


@pytest.mark.asyncio
async def test_admin_bridge_api(db_engine, jwt_headers: dict[str, str]) -> None:
    get_settings.cache_clear()
    application = create_app()
    factory = async_sessionmaker(
        bind=db_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def _override_db():
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    application.dependency_overrides[get_db_session] = _override_db
    application.state.redis = None

    async with factory() as session:
        agent = Agent(
            name="api-bridge-agent",
            api_key_hash=hash_api_key(generate_api_key()),
            hmac_secret=generate_hmac_secret(),
            is_active=True,
            status=EntityStatus.COMPLETED,
        )
        provider = Provider(
            name="API Bridge Co",
            slug="api-bridge-co",
            compliance_state=ComplianceState.CLEARED.value,
            settlement_preference=SettlementPreference.HOLD_USDC.value,
            status=EntityStatus.COMPLETED,
        )
        session.add_all([agent, provider])
        await session.commit()
        await session.refresh(agent)
        await session.refresh(provider)
        provider_id = str(provider.id)
        agent_id = str(agent.id)

    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        pol = await ac.get("/api/v1/admin/bridge/policy", headers=jwt_headers)
        assert pol.status_code == 200
        assert "money transmitter" in pol.json()["legal_hold"].lower()

        pref = await ac.patch(
            f"/api/v1/admin/bridge/providers/{provider_id}/preference",
            headers=jwt_headers,
            json={
                "settlement_preference": "auto_convert_ngn",
                "ngn_destination_ref": "vault:api-dest",
                "ngn_account_name": "API Bridge Co",
            },
        )
        assert pref.status_code == 200, pref.text
        assert pref.json()["settlement_preference"] == "auto_convert_ngn"

        # Create settled tx + bridge via service in session
        async with factory() as session:
            tx = Transaction(
                agent_id=agent_id,
                provider_id=provider_id,
                idempotency_key="api-bridge-1",
                amount=Decimal("1.25"),
                currency="USDC",
                onchain_tx_hash="0xapi01",
                confirmed_at=datetime.now(UTC),
                status=EntityStatus.COMPLETED,
            )
            session.add(tx)
            await session.commit()
            await session.refresh(tx)
            # reload provider with preference
            provider = (
                await session.execute(select(Provider).where(Provider.id == provider_id))
            ).scalar_one()
            svc = BridgeService(session, get_settings())
            payout = await svc.on_usdc_settled(tx, actor="system")
            await session.commit()
            payout_id = str(payout.id)

        detail = await ac.get(
            f"/api/v1/admin/bridge/payouts/{payout_id}",
            headers=jwt_headers,
        )
        assert detail.status_code == 200, detail.text
        assert detail.json()["payout_state"] == "ngn_payout_complete"
        assert detail.json()["sources"]

        start = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        end = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        recon = await ac.get(
            "/api/v1/admin/bridge/reconciliation",
            headers=jwt_headers,
            params={"start": start, "end": end},
        )
        assert recon.status_code == 200, recon.text
        body = recon.json()
        assert "total_usdc_settled" in body
        assert "lines" in body

        csv_export = await ac.get(
            "/api/v1/admin/bridge/reconciliation/export",
            headers=jwt_headers,
            params={"start": start, "end": end, "format": "csv"},
        )
        assert csv_export.status_code == 200
        assert "text/csv" in csv_export.headers.get("content-type", "")
        assert "transaction_id" in csv_export.text

    application.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_admin_bridge_requires_jwt(client: AsyncClient) -> None:
    r = await client.get("/api/v1/admin/bridge/policy")
    assert r.status_code == 401
