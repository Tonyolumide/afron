"""Compliance module — sits BEFORE settlement authorization.

=============================================================================
WHY THIS MODULE EXISTS (plain language for regulators, investors, counsel)
=============================================================================

This platform lets AI agents pay African fintech service providers in ways that
must remain lawful under Nigerian (and broader African) AML/CFT, identity, and
payments expectations. Settlement rails move value quickly; compliance must
still answer three questions before money is *authorized* to move:

  1. Who is the business receiving agent payments? (provider onboarding)
  2. Are they on sanctions / PEP / adverse lists we are obliged to check?
  3. Is agent payment behaviour looking like abuse, layering, or fraud?

We separate those concerns:

  • **Provider onboarding checks** are *blocking*. A provider does not become
    agent-payable until identity + sanctions screening clear (or a human
    reviewer explicitly clears them after manual review).

  • **Transaction-pattern checks** are *async by default*. Agents need
    sub-second payment paths. Pattern analysis runs after (or alongside) the
    payment path, flags anomalies for review, and only auto-blocks when a
    configurable risk threshold is crossed.

  • Every state change is written to **AuditLog** with actor, reason, and
    timestamps so a later investigation can reconstruct the decision chain.

LEGAL HOLD — REAL PROVIDERS NOT CONNECTED
-----------------------------------------
External BVN/NIN and sanctions APIs are deliberately **not** integrated yet.
Mock providers return clearly labelled stub data. Wire real vendors only after
legal review of: data minimization (NDPA), consent for identity resolution,
list licensing, and fail-closed vs provisional-pass policy for timeouts.

Settlement services MUST call ``SettlementGate.authorize`` (or equivalent)
before authorizing payment settlement. That gate only inspects durable
compliance state — it does not invent clearances.
=============================================================================
"""

from app.services.compliance.gate import SettlementAuthorization, SettlementGate
from app.services.compliance.service import ComplianceService
from app.services.compliance.state_machine import ComplianceStateMachine

__all__ = [
    "ComplianceService",
    "ComplianceStateMachine",
    "SettlementAuthorization",
    "SettlementGate",
]
