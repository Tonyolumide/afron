"""Compliance module tests — mock providers only, no real BVN/sanctions APIs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.enums import ComplianceState, EntityStatus
from app.core.security import create_access_token, generate_api_key, generate_hmac_secret, hash_api_key
from app.db.session import get_db_session
from app.main import create_app
from app.models.agent import Agent
from app.models.audit_log import AuditLog
from app.models.compliance_check import ComplianceCheck
from app.models.provider import Provider
from app.models.transaction import Transaction
from app.services.compliance.gate import SettlementGate
from app.services.compliance.service import ComplianceService
from app.services.compliance.state_machine import (
    ComplianceStateMachine,
    InvalidComplianceTransition,
)


@pytest_asyncio.fixture
async def agent_provider(db_session: AsyncSession) -> dict:
    agent = Agent(
        name="compliance-agent",
        api_key_hash=hash_api_key(generate_api_key()),
        hmac_secret=generate_hmac_secret(),
        is_active=True,
        status=EntityStatus.COMPLETED,
    )
    provider = Provider(
        name="Acme Data NG",
        slug="acme-data-ng",
        legal_name="Acme Data Nigeria Ltd",
        jurisdiction="NG",
        business_registration_ref="RC-123456",
        compliance_state=ComplianceState.PENDING_REVIEW.value,
        status=EntityStatus.PENDING,
    )
    db_session.add_all([agent, provider])
    await db_session.commit()
    await db_session.refresh(agent)
    await db_session.refresh(provider)
    return {"agent": agent, "provider": provider}


@pytest.fixture
def jwt_headers() -> dict[str, str]:
    get_settings.cache_clear()
    settings = get_settings()
    token = create_access_token("compliance.officer@example.com", settings, extra_claims={"role": "compliance"})
    return {"Authorization": f"Bearer {token}"}


# --- State machine ---


def test_state_machine_happy_path() -> None:
    s = ComplianceStateMachine.transition(
        ComplianceState.PENDING_REVIEW,
        ComplianceState.CLEARED,
        reason="ok",
        actor="system",
    )
    assert s == ComplianceState.CLEARED


def test_state_machine_flagged_to_manual_to_blocked() -> None:
    ComplianceStateMachine.transition(
        ComplianceState.PENDING_REVIEW,
        ComplianceState.FLAGGED,
        reason="hit",
        actor="system",
    )
    ComplianceStateMachine.transition(
        ComplianceState.FLAGGED,
        ComplianceState.MANUAL_REVIEW,
        reason="ops",
        actor="operator:a",
    )
    end = ComplianceStateMachine.transition(
        ComplianceState.MANUAL_REVIEW,
        ComplianceState.BLOCKED,
        reason="confirmed",
        actor="operator:a",
    )
    assert end == ComplianceState.BLOCKED


def test_state_machine_rejects_illegal() -> None:
    with pytest.raises(InvalidComplianceTransition):
        ComplianceStateMachine.transition(
            ComplianceState.CLEARED,
            ComplianceState.FLAGGED,
            reason="nope",
            actor="system",
        )


# --- Onboarding ---


@pytest.mark.asyncio
async def test_provider_onboarding_clears(
    db_session: AsyncSession, agent_provider: dict
) -> None:
    provider = agent_provider["provider"]
    svc = ComplianceService(db_session, get_settings())
    check = await svc.run_provider_onboarding(provider, actor="system")
    await db_session.commit()

    assert check.check_type == "provider_onboarding"
    assert check.blocks_settlement is True
    assert check.compliance_state == ComplianceState.CLEARED.value
    assert check.decision == "pass"
    assert provider.compliance_state == ComplianceState.CLEARED.value
    assert provider.compliance_cleared_at is not None
    raw = check.raw_result or ""
    assert "_mock" in raw

    audits = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.subject_id == str(check.id))
        )
    ).scalars().all()
    # at least start + transition audits (start is on provider subject)
    all_audits = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.event_type.like("compliance.%")
            )
        )
    ).scalars().all()
    assert any(a.event_type == "compliance.onboarding.started" for a in all_audits)
    assert any(a.event_type == "compliance.state_transition" for a in all_audits)


@pytest.mark.asyncio
async def test_provider_onboarding_sanctions_hard_fail(db_session: AsyncSession) -> None:
    provider = Provider(
        name="Bad Co",
        slug="sanctioned-co",
        legal_name="SANCTIONED_ENTITY Holdings",
        jurisdiction="NG",
        compliance_state=ComplianceState.PENDING_REVIEW.value,
        status=EntityStatus.PENDING,
    )
    db_session.add(provider)
    await db_session.commit()
    await db_session.refresh(provider)

    svc = ComplianceService(db_session, get_settings())
    check = await svc.run_provider_onboarding(provider, actor="system")
    await db_session.commit()

    assert check.compliance_state == ComplianceState.BLOCKED.value
    assert provider.compliance_state == ComplianceState.BLOCKED.value
    assert check.decision == "fail"


# --- Pattern checks ---


@pytest.mark.asyncio
async def test_pattern_check_clears_low_risk(
    db_session: AsyncSession, agent_provider: dict
) -> None:
    agent = agent_provider["agent"]
    provider = agent_provider["provider"]
    provider.compliance_state = ComplianceState.CLEARED.value
    # Make provider "old" enough
    provider.created_at = datetime.now(UTC) - timedelta(days=30)
    await db_session.commit()

    svc = ComplianceService(db_session, get_settings())
    check = await svc.run_transaction_pattern_check(
        agent_id=str(agent.id),
        provider_id=str(provider.id),
        actor="system",
    )
    await db_session.commit()
    assert check.check_type == "transaction_pattern"
    assert check.blocks_settlement is False
    assert check.compliance_state == ComplianceState.CLEARED.value
    assert (check.risk_score or 0) < get_settings().compliance_pattern_flag_threshold


@pytest.mark.asyncio
async def test_pattern_check_flags_unverified_new_provider(
    db_session: AsyncSession, agent_provider: dict
) -> None:
    agent = agent_provider["agent"]
    provider = agent_provider["provider"]
    # New + not cleared
    provider.compliance_state = ComplianceState.PENDING_REVIEW.value
    provider.created_at = datetime.now(UTC)
    await db_session.commit()

    svc = ComplianceService(db_session, get_settings())
    check = await svc.run_transaction_pattern_check(
        agent_id=str(agent.id),
        provider_id=str(provider.id),
        actor="system",
    )
    await db_session.commit()
    assert check.compliance_state == ComplianceState.FLAGGED.value
    assert check.decision == "review"
    assert check.blocks_settlement is False  # does not block payment hot path


@pytest.mark.asyncio
async def test_pattern_auto_block(db_session: AsyncSession) -> None:
    agent = Agent(
        name="agent-ABUSE_SIGNATURE",
        api_key_hash=hash_api_key(generate_api_key()),
        hmac_secret=generate_hmac_secret(),
        is_active=True,
        status=EntityStatus.COMPLETED,
    )
    db_session.add(agent)
    await db_session.commit()
    await db_session.refresh(agent)

    # Lower threshold for test via settings object
    settings = get_settings()
    # abuse signature alone is +50; also deactivate path uses auto_block 85
    # Add volume to push over 85: create many txs
    # Simpler: use abuse (+50) + inactive won't work. Use flagged + abuse.
    agent.status = EntityStatus.FLAGGED  # +25 → 75, still under 85
    await db_session.commit()

    # Force auto-block by setting threshold low on a copy
    class _S:
        compliance_policy_version = settings.compliance_policy_version
        compliance_mock_identity_mode = "pass"
        compliance_mock_sanctions_mode = "pass"
        compliance_pattern_flag_threshold = 40
        compliance_pattern_auto_block_threshold = 50  # abuse 50 hits this
        compliance_volume_spike_count = 50
        compliance_volume_spike_window_seconds = 300
        compliance_new_provider_max_age_seconds = 86400

    svc = ComplianceService(db_session, _S())  # type: ignore[arg-type]
    check = await svc.run_transaction_pattern_check(
        agent_id=str(agent.id), actor="system"
    )
    await db_session.commit()
    await db_session.refresh(agent)

    assert check.compliance_state == ComplianceState.BLOCKED.value
    assert check.blocks_settlement is True
    assert agent.is_active is False


# --- Settlement gate ---


@pytest.mark.asyncio
async def test_settlement_gate_denies_uncleared_provider(
    db_session: AsyncSession, agent_provider: dict
) -> None:
    provider = agent_provider["provider"]
    agent = agent_provider["agent"]
    gate = SettlementGate(db_session, get_settings())
    auth = await gate.authorize(
        provider_id=str(provider.id), agent_id=str(agent.id)
    )
    assert auth.allowed is False
    assert any("provider_not_cleared" in r for r in auth.reasons)


@pytest.mark.asyncio
async def test_settlement_gate_allows_cleared(
    db_session: AsyncSession, agent_provider: dict
) -> None:
    provider = agent_provider["provider"]
    agent = agent_provider["agent"]
    svc = ComplianceService(db_session, get_settings())
    await svc.run_provider_onboarding(provider, actor="system")
    await db_session.commit()

    gate = SettlementGate(db_session, get_settings())
    auth = await gate.authorize(
        provider_id=str(provider.id), agent_id=str(agent.id)
    )
    assert auth.allowed is True
    assert auth.provider_state == ComplianceState.CLEARED.value


# --- Admin API ---


@pytest.mark.asyncio
async def test_admin_api_requires_jwt(client: AsyncClient) -> None:
    r = await client.get("/api/v1/admin/compliance/queue")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_admin_onboard_and_review_flow(
    db_engine, jwt_headers: dict[str, str]
) -> None:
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
    application.state.rate_limiter = None

    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # Policy
        pol = await ac.get("/api/v1/admin/compliance/policy", headers=jwt_headers)
        assert pol.status_code == 200
        assert "legal_hold" in pol.json()
        assert "provider_onboarding" in pol.json()["check_types"]

        # Register + onboard
        onboard = await ac.post(
            "/api/v1/admin/compliance/providers",
            headers=jwt_headers,
            json={
                "name": "PayCorp NG",
                "slug": "paycorp-ng",
                "legal_name": "PayCorp Nigeria Ltd",
                "business_registration_ref": "RC-999",
                "jurisdiction": "NG",
            },
        )
        assert onboard.status_code == 200, onboard.text
        body = onboard.json()
        assert body["compliance_state"] == "cleared"
        check_id = body["check"]["id"]
        provider_id = body["provider_id"]

        # Gate should allow
        gate = await ac.get(
            "/api/v1/admin/compliance/gate",
            headers=jwt_headers,
            params={"provider_id": provider_id},
        )
        assert gate.status_code == 200
        assert gate.json()["allowed"] is True

        # Create flagged check via pattern on abuse agent
        async with factory() as session:
            agent = Agent(
                name="ABUSE_SIGNATURE-bot",
                api_key_hash=hash_api_key(generate_api_key()),
                hmac_secret=generate_hmac_secret(),
                is_active=True,
                status=EntityStatus.FLAGGED,
            )
            session.add(agent)
            await session.commit()
            await session.refresh(agent)
            agent_id = str(agent.id)

        # Use low auto-block via pattern run — may block; for review flow use soft flag
        # Register another unverified provider payment pattern
        async with factory() as session:
            agent2 = Agent(
                name="normal-agent",
                api_key_hash=hash_api_key(generate_api_key()),
                hmac_secret=generate_hmac_secret(),
                is_active=True,
                status=EntityStatus.COMPLETED,
            )
            new_p = Provider(
                name="Brand New",
                slug="brand-new-flag",
                compliance_state=ComplianceState.PENDING_REVIEW.value,
                status=EntityStatus.PENDING,
            )
            session.add_all([agent2, new_p])
            await session.commit()
            await session.refresh(agent2)
            await session.refresh(new_p)
            a2, p2 = str(agent2.id), str(new_p.id)

        pattern = await ac.post(
            "/api/v1/admin/compliance/patterns/run",
            headers=jwt_headers,
            json={"agent_id": a2, "provider_id": p2},
        )
        assert pattern.status_code == 200, pattern.text
        assert pattern.json()["compliance_state"] == "flagged"
        flagged_id = pattern.json()["id"]

        queue = await ac.get("/api/v1/admin/compliance/queue", headers=jwt_headers)
        assert queue.status_code == 200
        assert queue.json()["count"] >= 1

        # Manual review → clear
        decision = await ac.post(
            f"/api/v1/admin/compliance/checks/{flagged_id}/decision",
            headers=jwt_headers,
            json={"action": "clear", "notes": "False positive after manual review"},
        )
        assert decision.status_code == 200, decision.text
        assert decision.json()["compliance_state"] == "cleared"
        assert decision.json()["reviewed_by"] is not None

    application.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_admin_block_path(db_engine, jwt_headers: dict[str, str]) -> None:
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

    # Seed a flagged onboarding check
    async with factory() as session:
        provider = Provider(
            name="Review Me",
            slug="review-me",
            legal_name="REVIEW_ENTITY Corp",
            jurisdiction="NG",
            compliance_state=ComplianceState.PENDING_REVIEW.value,
            status=EntityStatus.PENDING,
        )
        session.add(provider)
        await session.commit()
        await session.refresh(provider)
        svc = ComplianceService(session, get_settings())
        # mock identity review mode via name REVIEW_ENTITY
        check = await svc.run_provider_onboarding(provider, actor="system")
        await session.commit()
        check_id = str(check.id)
        assert check.compliance_state == ComplianceState.FLAGGED.value

    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        blocked = await ac.post(
            f"/api/v1/admin/compliance/checks/{check_id}/decision",
            headers=jwt_headers,
            json={"action": "block", "notes": "Confirmed adverse media match"},
        )
        assert blocked.status_code == 200, blocked.text
        assert blocked.json()["compliance_state"] == "blocked"

    application.dependency_overrides.clear()
