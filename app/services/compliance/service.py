"""ComplianceService — orchestrates checks, state transitions, and audit writes.

WHY BEFORE SETTLEMENT
---------------------
ADR-0001: settlement authorization is a function of a recorded compliance
PASS (or explicit provisional policy). This service is the only supported way
to create and advance ComplianceCheck rows so settlement cannot "self-clear."
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.enums import (
    ComplianceCheckType,
    ComplianceDecision,
    ComplianceState,
    EntityStatus,
)
from app.core.logging import get_logger, get_request_id
from app.models.agent import Agent
from app.models.audit_log import AuditLog
from app.models.compliance_check import ComplianceCheck
from app.models.provider import Provider
from app.models.transaction import Transaction
from app.services.compliance.providers.interface import (
    IdentityVerificationProvider,
    SanctionsScreeningProvider,
)
from app.services.compliance.providers.mock_identity import MockIdentityProvider
from app.services.compliance.providers.mock_sanctions import MockSanctionsProvider
from app.services.compliance.state_machine import (
    ComplianceStateMachine,
    InvalidComplianceTransition,
)

logger = get_logger(__name__)

POLICY_DOC = {
    "provider_onboarding": (
        "WHY — Provider onboarding check: Before a data/service provider can "
        "receive payments from AI agents, we must know the business is a real, "
        "identifiable entity and is not an obvious sanctions/PEP hit. Agent "
        "payments are high-velocity and low-ticket; without onboarding gates, "
        "bad actors could stand up shell 'providers' and cash out via the "
        "off-ramp. This check runs once at registration (and on re-screen "
        "policy later), blocks settlement until CLEARED, and records mock "
        "or real vendor references for audit."
    ),
    "transaction_pattern": (
        "WHY — Transaction-pattern check: Real-time blocking of every micro "
        "payment would destroy the agent UX (latency, false positives). "
        "Instead we continuously score behavioural risk: sudden volume spikes, "
        "payments to brand-new unverified providers, and simple abuse "
        "signatures. Hits FLAG for async human review without stopping the "
        "payment — unless risk crosses a configured auto-block threshold, "
        "which freezes the agent to limit loss. This balances speed for "
        "legitimate agents with accountability for abuse."
    ),
}


@dataclass
class TransitionResult:
    check: ComplianceCheck
    from_state: str
    to_state: str
    actor: str
    reason: str


class ComplianceService:
    """Create checks, run mock/real providers, advance state machine, audit."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings | None = None,
        *,
        identity_provider: IdentityVerificationProvider | None = None,
        sanctions_provider: SanctionsScreeningProvider | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.identity = identity_provider or MockIdentityProvider(
            mode=self.settings.compliance_mock_identity_mode
        )
        self.sanctions = sanctions_provider or MockSanctionsProvider(
            mode=self.settings.compliance_mock_sanctions_mode
        )

    # ------------------------------------------------------------------
    # Audit helper
    # ------------------------------------------------------------------

    async def _audit(
        self,
        *,
        event_type: str,
        actor: str,
        subject_type: str,
        subject_id: str | None,
        transaction_id: str | None,
        payload: dict[str, Any],
        status: EntityStatus = EntityStatus.COMPLETED,
    ) -> AuditLog:
        entry = AuditLog(
            event_type=event_type,
            actor=actor,
            subject_type=subject_type,
            subject_id=subject_id,
            request_id=get_request_id(),
            transaction_id=transaction_id,
            payload=json.dumps(payload, default=str),
            status=status,
        )
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def transition(
        self,
        check: ComplianceCheck,
        target: ComplianceState | str,
        *,
        actor: str,
        reason: str,
        notes: str | None = None,
        decision: ComplianceDecision | str | None = None,
    ) -> TransitionResult:
        """Advance compliance_state with validation + AuditLog write."""
        from_state = check.compliance_state
        to_state = ComplianceStateMachine.transition(
            from_state, target, reason=reason, actor=actor
        )
        check.compliance_state = to_state.value
        if decision is not None:
            check.decision = (
                decision.value if isinstance(decision, ComplianceDecision) else decision
            )
        if notes is not None:
            check.review_notes = notes
        if to_state in {ComplianceState.CLEARED, ComplianceState.BLOCKED, ComplianceState.MANUAL_REVIEW}:
            if actor.startswith("operator:") or actor.startswith("admin:"):
                check.reviewed_by = actor
                check.reviewed_at = datetime.now(UTC)

        # Map EntityStatus for shared mixin dashboards
        if to_state == ComplianceState.CLEARED:
            check.status = EntityStatus.COMPLETED
        elif to_state == ComplianceState.BLOCKED:
            check.status = EntityStatus.FAILED
        elif to_state in {ComplianceState.FLAGGED, ComplianceState.MANUAL_REVIEW}:
            check.status = EntityStatus.FLAGGED
        else:
            check.status = EntityStatus.PENDING

        await self.session.flush()

        await self._audit(
            event_type="compliance.state_transition",
            actor=actor,
            subject_type="compliance_check",
            subject_id=str(check.id),
            transaction_id=check.transaction_id,
            payload={
                "check_id": str(check.id),
                "check_type": check.check_type,
                "from_state": from_state,
                "to_state": to_state.value,
                "reason": reason,
                "notes": notes,
                "decision": check.decision,
                "risk_score": check.risk_score,
                "policy_version": check.policy_version,
                "why": POLICY_DOC.get(check.check_type, ""),
            },
        )
        logger.info(
            "compliance_transition",
            check_id=str(check.id),
            from_state=from_state,
            to_state=to_state.value,
            actor=actor,
            reason=reason,
        )
        return TransitionResult(
            check=check,
            from_state=from_state,
            to_state=to_state.value,
            actor=actor,
            reason=reason,
        )

    # ------------------------------------------------------------------
    # (a) Provider onboarding
    # ------------------------------------------------------------------

    async def run_provider_onboarding(
        self,
        provider: Provider,
        *,
        actor: str = "system",
        legal_name: str | None = None,
        registration_ref: str | None = None,
        jurisdiction: str | None = None,
    ) -> ComplianceCheck:
        """Run identity + sanctions for a provider registering as agent-payable.

        WHY: See POLICY_DOC['provider_onboarding']. Blocking check.
        """
        legal = legal_name or provider.legal_name or provider.name
        reg = registration_ref or provider.business_registration_ref
        juris = jurisdiction or provider.jurisdiction or "NG"

        provider.legal_name = legal
        provider.business_registration_ref = reg
        provider.jurisdiction = juris
        provider.compliance_state = ComplianceState.PENDING_REVIEW.value

        check = ComplianceCheck(
            provider_id=str(provider.id),
            transaction_id=None,
            agent_id=None,
            check_type=ComplianceCheckType.PROVIDER_ONBOARDING.value,
            compliance_state=ComplianceState.PENDING_REVIEW.value,
            policy_version=self.settings.compliance_policy_version,
            blocks_settlement=True,
            status=EntityStatus.PENDING,
            reasons=POLICY_DOC["provider_onboarding"],
        )
        self.session.add(check)
        await self.session.flush()

        await self._audit(
            event_type="compliance.onboarding.started",
            actor=actor,
            subject_type="provider",
            subject_id=str(provider.id),
            transaction_id=None,
            payload={
                "check_id": str(check.id),
                "legal_name": legal,
                "jurisdiction": juris,
                "why": POLICY_DOC["provider_onboarding"],
                "providers": {
                    "identity": self.identity.code,
                    "sanctions": self.sanctions.code,
                },
                "legal_hold": "Real BVN/NIN/sanctions APIs not connected",
            },
        )

        identity = await self.identity.verify_business(
            legal_name=legal,
            registration_ref=reg,
            jurisdiction=juris,
        )
        screening = await self.sanctions.screen_entity(
            name=legal,
            jurisdiction=juris,
            entity_type="organization",
        )

        raw = {
            "identity": {
                "provider": identity.provider_code,
                "matched": identity.matched,
                "reference_id": identity.reference_id,
                "error": identity.error,
                "raw": identity.raw,
            },
            "sanctions": {
                "provider": screening.provider_code,
                "cleared": screening.cleared,
                "reference_id": screening.reference_id,
                "hits": [
                    {
                        "list": h.list_name,
                        "score": h.match_score,
                        "name": h.matched_name,
                    }
                    for h in screening.hits
                ],
                "raw": screening.raw,
            },
            "_mock": identity.is_mock or screening.is_mock,
        }
        check.raw_result = json.dumps(raw, default=str)
        check.screening_provider = f"{self.identity.code}+{self.sanctions.code}"
        check.provider_ref = f"{identity.reference_id}|{screening.reference_id}"

        # Decision logic
        if not identity.matched or not screening.cleared:
            if screening.hits and any(h.match_score >= 0.9 for h in screening.hits):
                # High-confidence mock/real hit → flag then prefer block path
                check.risk_score = 95
                check.decision = ComplianceDecision.FAIL.value
                await self.transition(
                    check,
                    ComplianceState.FLAGGED,
                    actor=actor,
                    reason="sanctions_or_identity_hard_fail",
                    decision=ComplianceDecision.FAIL,
                )
                # Escalate immediately to blocked for hard sanctions fail on onboarding
                await self.transition(
                    check,
                    ComplianceState.BLOCKED,
                    actor=actor,
                    reason="onboarding_hard_fail_auto_block",
                    decision=ComplianceDecision.FAIL,
                )
                provider.compliance_state = ComplianceState.BLOCKED.value
                provider.status = EntityStatus.FAILED
            else:
                check.risk_score = 60
                check.decision = ComplianceDecision.REVIEW.value
                await self.transition(
                    check,
                    ComplianceState.FLAGGED,
                    actor=actor,
                    reason="identity_or_sanctions_requires_review",
                    decision=ComplianceDecision.REVIEW,
                )
                provider.compliance_state = ComplianceState.FLAGGED.value
                provider.status = EntityStatus.FLAGGED
        else:
            # Soft review mode from mocks
            if identity.raw.get("mode") == "review" or screening.raw.get("mode") == "review":
                check.risk_score = 45
                check.decision = ComplianceDecision.REVIEW.value
                await self.transition(
                    check,
                    ComplianceState.FLAGGED,
                    actor=actor,
                    reason="provider_returned_ambiguous_match",
                    decision=ComplianceDecision.REVIEW,
                )
                provider.compliance_state = ComplianceState.FLAGGED.value
                provider.status = EntityStatus.FLAGGED
            else:
                check.risk_score = 5
                check.decision = ComplianceDecision.PASS.value
                await self.transition(
                    check,
                    ComplianceState.CLEARED,
                    actor=actor,
                    reason="onboarding_identity_and_sanctions_pass",
                    decision=ComplianceDecision.PASS,
                )
                provider.compliance_state = ComplianceState.CLEARED.value
                provider.compliance_cleared_at = datetime.now(UTC)
                provider.status = EntityStatus.COMPLETED

        await self.session.flush()
        return check

    # ------------------------------------------------------------------
    # (b) Transaction pattern (async / non-blocking by default)
    # ------------------------------------------------------------------

    async def run_transaction_pattern_check(
        self,
        *,
        agent_id: str,
        provider_id: str | None = None,
        transaction_id: str | None = None,
        actor: str = "system",
    ) -> ComplianceCheck:
        """Score agent behaviour; flag or auto-block. Does not block hot path.

        WHY: See POLICY_DOC['transaction_pattern'].
        Call this from a worker/queue after settlement or on a schedule —
        never await it on the agent payment critical path unless you accept
        the latency trade-off.
        """
        agent = (
            await self.session.execute(select(Agent).where(Agent.id == agent_id))
        ).scalar_one_or_none()
        if agent is None:
            raise ValueError(f"Agent not found: {agent_id}")

        provider: Provider | None = None
        if provider_id:
            provider = (
                await self.session.execute(
                    select(Provider).where(Provider.id == provider_id)
                )
            ).scalar_one_or_none()

        signals: list[dict[str, Any]] = []
        score = 0

        # Signal 1: volume spike in window
        window = timedelta(seconds=self.settings.compliance_volume_spike_window_seconds)
        since = datetime.now(UTC) - window
        count_q = await self.session.execute(
            select(func.count())
            .select_from(Transaction)
            .where(Transaction.agent_id == agent_id)
            .where(Transaction.created_at >= since)
        )
        tx_count = int(count_q.scalar_one() or 0)
        if tx_count >= self.settings.compliance_volume_spike_count:
            bump = min(40, 10 + (tx_count - self.settings.compliance_volume_spike_count))
            score += bump
            signals.append(
                {
                    "code": "volume_spike",
                    "tx_count": tx_count,
                    "window_seconds": self.settings.compliance_volume_spike_window_seconds,
                    "threshold": self.settings.compliance_volume_spike_count,
                    "score_delta": bump,
                    "why": "Sudden burst of agent payments can indicate compromised keys or abuse bots.",
                }
            )

        # Signal 2: payment to newly registered / unverified provider
        if provider is not None:
            age_ok = True
            if provider.created_at is not None:
                created = provider.created_at
                if created.tzinfo is None:
                    created = created.replace(tzinfo=UTC)
                age = (datetime.now(UTC) - created).total_seconds()
                age_ok = age >= self.settings.compliance_new_provider_max_age_seconds
            unverified = provider.compliance_state != ComplianceState.CLEARED.value
            if not age_ok or unverified:
                # Unverified alone must clear the default flag threshold (40)
                bump = 45 if unverified else 25
                if not age_ok and unverified:
                    bump = 55
                score += bump
                signals.append(
                    {
                        "code": "new_or_unverified_provider",
                        "provider_id": str(provider.id),
                        "provider_compliance_state": provider.compliance_state,
                        "score_delta": bump,
                        "why": (
                            "Paying a brand-new or not-yet-cleared provider is a "
                            "common mule / cash-out pattern."
                        ),
                    }
                )

        # Signal 3: simple abuse signature — agent already blocked/flagged
        if not agent.is_active:
            score += 50
            signals.append(
                {
                    "code": "inactive_agent",
                    "score_delta": 50,
                    "why": "Inactive agents should not keep generating payment volume.",
                }
            )
        if agent.status == EntityStatus.FLAGGED:
            score += 25
            signals.append(
                {
                    "code": "agent_already_flagged",
                    "score_delta": 25,
                    "why": "Prior flags increase residual risk of continued abuse.",
                }
            )

        # Signal 4: fixture abuse marker in agent name (tests / demos)
        if agent.name and "ABUSE_SIGNATURE" in agent.name.upper():
            score += 50
            signals.append(
                {
                    "code": "known_abuse_signature",
                    "score_delta": 50,
                    "why": "Name matched internal abuse fixture signature.",
                }
            )

        score = min(100, score)
        check = ComplianceCheck(
            agent_id=str(agent.id),
            provider_id=str(provider.id) if provider else None,
            transaction_id=transaction_id,
            check_type=ComplianceCheckType.TRANSACTION_PATTERN.value,
            compliance_state=ComplianceState.PENDING_REVIEW.value,
            policy_version=self.settings.compliance_policy_version,
            blocks_settlement=False,  # pattern checks do not block hot path by default
            risk_score=score,
            reasons=POLICY_DOC["transaction_pattern"],
            raw_result=json.dumps(
                {
                    "signals": signals,
                    "score": score,
                    "thresholds": {
                        "flag": self.settings.compliance_pattern_flag_threshold,
                        "auto_block": self.settings.compliance_pattern_auto_block_threshold,
                    },
                    "_mock_note": "Heuristic engine only — not a licensed fraud product",
                },
                default=str,
            ),
            screening_provider="internal_pattern_engine",
            provider_ref=f"pattern-{uuid4().hex[:12]}",
            status=EntityStatus.PENDING,
        )
        self.session.add(check)
        await self.session.flush()

        await self._audit(
            event_type="compliance.pattern.started",
            actor=actor,
            subject_type="agent",
            subject_id=str(agent.id),
            transaction_id=transaction_id,
            payload={
                "check_id": str(check.id),
                "score": score,
                "signals": signals,
                "why": POLICY_DOC["transaction_pattern"],
            },
        )

        flag_t = self.settings.compliance_pattern_flag_threshold
        block_t = self.settings.compliance_pattern_auto_block_threshold

        if score >= block_t:
            check.decision = ComplianceDecision.FAIL.value
            check.blocks_settlement = True  # auto-block may freeze future settlement
            await self.transition(
                check,
                ComplianceState.BLOCKED,
                actor=actor,
                reason=f"auto_block_threshold score={score}>={block_t}",
                decision=ComplianceDecision.FAIL,
            )
            agent.is_active = False
            agent.status = EntityStatus.FAILED
            await self._audit(
                event_type="compliance.pattern.auto_block",
                actor=actor,
                subject_type="agent",
                subject_id=str(agent.id),
                transaction_id=transaction_id,
                payload={
                    "check_id": str(check.id),
                    "score": score,
                    "threshold": block_t,
                    "action": "agent_deactivated",
                },
                status=EntityStatus.FAILED,
            )
        elif score >= flag_t:
            check.decision = ComplianceDecision.REVIEW.value
            await self.transition(
                check,
                ComplianceState.FLAGGED,
                actor=actor,
                reason=f"flag_threshold score={score}>={flag_t}",
                decision=ComplianceDecision.REVIEW,
            )
            if agent.status != EntityStatus.FAILED:
                agent.status = EntityStatus.FLAGGED
        else:
            check.decision = ComplianceDecision.PASS.value
            await self.transition(
                check,
                ComplianceState.CLEARED,
                actor=actor,
                reason=f"pattern_score_ok score={score}",
                decision=ComplianceDecision.PASS,
            )

        await self.session.flush()
        return check

    # ------------------------------------------------------------------
    # Admin review actions
    # ------------------------------------------------------------------

    async def enqueue_manual_review(
        self,
        check: ComplianceCheck,
        *,
        actor: str,
        reason: str = "operator_opened_manual_review",
    ) -> ComplianceCheck:
        await self.transition(
            check,
            ComplianceState.MANUAL_REVIEW,
            actor=actor,
            reason=reason,
        )
        return check

    async def admin_clear(
        self,
        check: ComplianceCheck,
        *,
        actor: str,
        notes: str,
    ) -> ComplianceCheck:
        """Human clears a flagged/manual_review check."""
        if not notes:
            raise ValueError("Review notes are required to clear a compliance check")
        # Prefer path: flagged → manual_review → cleared
        current = ComplianceStateMachine.parse(check.compliance_state)
        if current == ComplianceState.FLAGGED:
            await self.transition(
                check,
                ComplianceState.MANUAL_REVIEW,
                actor=actor,
                reason="admin_started_manual_review",
                notes=notes,
            )
        await self.transition(
            check,
            ComplianceState.CLEARED,
            actor=actor,
            reason="admin_cleared",
            notes=notes,
            decision=ComplianceDecision.PASS,
        )
        if check.provider_id and check.check_type == ComplianceCheckType.PROVIDER_ONBOARDING.value:
            provider = (
                await self.session.execute(
                    select(Provider).where(Provider.id == check.provider_id)
                )
            ).scalar_one_or_none()
            if provider:
                provider.compliance_state = ComplianceState.CLEARED.value
                provider.compliance_cleared_at = datetime.now(UTC)
                provider.status = EntityStatus.COMPLETED
        if check.agent_id and check.check_type == ComplianceCheckType.TRANSACTION_PATTERN.value:
            agent = (
                await self.session.execute(select(Agent).where(Agent.id == check.agent_id))
            ).scalar_one_or_none()
            if agent and agent.status == EntityStatus.FLAGGED:
                agent.status = EntityStatus.COMPLETED
                agent.is_active = True
        await self.session.flush()
        return check

    async def admin_block(
        self,
        check: ComplianceCheck,
        *,
        actor: str,
        notes: str,
    ) -> ComplianceCheck:
        if not notes:
            raise ValueError("Review notes are required to block a compliance check")
        current = ComplianceStateMachine.parse(check.compliance_state)
        if current == ComplianceState.FLAGGED:
            await self.transition(
                check,
                ComplianceState.MANUAL_REVIEW,
                actor=actor,
                reason="admin_started_manual_review",
                notes=notes,
            )
        await self.transition(
            check,
            ComplianceState.BLOCKED,
            actor=actor,
            reason="admin_blocked",
            notes=notes,
            decision=ComplianceDecision.FAIL,
        )
        check.blocks_settlement = True
        if check.provider_id and check.check_type == ComplianceCheckType.PROVIDER_ONBOARDING.value:
            provider = (
                await self.session.execute(
                    select(Provider).where(Provider.id == check.provider_id)
                )
            ).scalar_one_or_none()
            if provider:
                provider.compliance_state = ComplianceState.BLOCKED.value
                provider.status = EntityStatus.FAILED
        if check.agent_id:
            agent = (
                await self.session.execute(select(Agent).where(Agent.id == check.agent_id))
            ).scalar_one_or_none()
            if agent:
                agent.is_active = False
                agent.status = EntityStatus.FAILED
        await self.session.flush()
        return check

    async def list_review_queue(
        self,
        *,
        states: list[str] | None = None,
        limit: int = 50,
    ) -> list[ComplianceCheck]:
        states = states or [
            ComplianceState.FLAGGED.value,
            ComplianceState.MANUAL_REVIEW.value,
            ComplianceState.PENDING_REVIEW.value,
        ]
        result = await self.session.execute(
            select(ComplianceCheck)
            .where(ComplianceCheck.compliance_state.in_(states))
            .order_by(ComplianceCheck.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_check(self, check_id: str) -> ComplianceCheck | None:
        result = await self.session.execute(
            select(ComplianceCheck).where(ComplianceCheck.id == check_id)
        )
        return result.scalar_one_or_none()
