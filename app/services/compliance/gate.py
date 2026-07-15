"""Pre-settlement authorization gate.

WHY THIS GATE EXISTS
--------------------
Settlement code (x402 client/server) must not invent its own notion of
"compliant enough." Authorization is a yes/no derived only from durable
compliance state (provider CLEARED, agent not BLOCKED). If the gate denies,
settlement must not run — full stop. Pattern flags do not deny by default
(agents need speed); onboarding and auto-block do.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.enums import ComplianceState
from app.core.logging import get_logger
from app.models.agent import Agent
from app.models.provider import Provider
from app.services.compliance.state_machine import ComplianceStateMachine

logger = get_logger(__name__)


@dataclass
class SettlementAuthorization:
    """Result of the pre-settlement compliance gate."""

    allowed: bool
    reasons: list[str] = field(default_factory=list)
    provider_state: str | None = None
    agent_active: bool | None = None
    policy_version: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def raise_if_denied(self) -> None:
        if not self.allowed:
            raise SettlementDeniedError("; ".join(self.reasons) or "compliance_denied")


class SettlementDeniedError(PermissionError):
    """Raised when settlement is attempted without compliance authorization."""


class SettlementGate:
    """Call BEFORE settlement authorization — never after money moves."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings or get_settings()

    async def authorize(
        self,
        *,
        provider_id: str | None = None,
        agent_id: str | None = None,
    ) -> SettlementAuthorization:
        """Return whether settlement may proceed.

        Rules (v0.1 mock policy):
          1. If COMPLIANCE_REQUIRE_PROVIDER_CLEARED and provider_id set:
             provider.compliance_state must be CLEARED.
          2. If agent_id set: agent must be active and not FAILED status
             consistent with auto-block.
          3. Transaction-pattern FLAGGED does NOT deny (async review).
        """
        reasons: list[str] = []
        details: dict[str, Any] = {
            "why": (
                "Settlement is only authorized when durable compliance state "
                "permits it. This gate does not call external APIs."
            ),
            "legal_hold": "Real identity/sanctions vendors not connected",
        }
        provider_state: str | None = None
        agent_active: bool | None = None

        if provider_id and self.settings.compliance_require_provider_cleared:
            provider = (
                await self.session.execute(
                    select(Provider).where(Provider.id == provider_id)
                )
            ).scalar_one_or_none()
            if provider is None:
                reasons.append("provider_not_found")
            else:
                provider_state = provider.compliance_state
                details["provider_id"] = str(provider.id)
                details["provider_slug"] = provider.slug
                if not ComplianceStateMachine.allows_settlement(provider.compliance_state):
                    reasons.append(
                        f"provider_not_cleared:{provider.compliance_state}"
                    )

        if agent_id:
            agent = (
                await self.session.execute(select(Agent).where(Agent.id == agent_id))
            ).scalar_one_or_none()
            if agent is None:
                reasons.append("agent_not_found")
            else:
                agent_active = agent.is_active
                details["agent_id"] = str(agent.id)
                details["agent_status"] = (
                    agent.status.value if hasattr(agent.status, "value") else str(agent.status)
                )
                if not agent.is_active:
                    reasons.append("agent_inactive_or_auto_blocked")
                # Explicit blocked-like entity status
                if str(agent.status) in {"failed", "Failed"} or (
                    hasattr(agent.status, "value") and agent.status.value == "failed"
                ):
                    reasons.append("agent_status_failed")

        allowed = len(reasons) == 0
        auth = SettlementAuthorization(
            allowed=allowed,
            reasons=reasons,
            provider_state=provider_state,
            agent_active=agent_active,
            policy_version=self.settings.compliance_policy_version,
            details=details,
        )
        logger.info(
            "settlement_gate",
            allowed=allowed,
            reasons=reasons,
            provider_state=provider_state,
            agent_active=agent_active,
        )
        return auth
