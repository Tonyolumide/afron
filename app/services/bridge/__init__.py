"""NGN settlement bridge — optional post-x402 USDC → NGN orchestration.

=============================================================================
WHY THIS MODULE EXISTS
=============================================================================
x402 settles value in USDC (stablecoin) on Base. Many Nigerian / African
provider partners want Naira (NGN) in a local bank account, not crypto
custody. This bridge is an **optional step after USDC settlement confirms**:

  1. Provider prefers HOLD_USDC  → stop; leave funds as settled USDC.
  2. Provider prefers AUTO_CONVERT_NGN → orchestrate a licensed off-ramp
     partner to pay NGN, then reconcile.

WHAT WE ARE NOT
---------------
We are **not** a bank or money transmitter. Real NGN rails are provided by a
licensed off-ramp partner (stubbed until integration). This module owns:

  • Preference routing (hold vs convert)
  • Explicit payout state machine (no ambiguous "lost" funds)
  • Traceability USDC settlement → NGN payout (rate, timestamps)
  • Retries when off-ramp fails
  • Auditor-facing reconciliation reports

LEGAL / LICENSING HOLD
----------------------
Do not process real customer NGN until a licensed partner is contracted and
counsel signs off. MockOffRampProvider labels every response with _mock=True.
=============================================================================
"""

from app.services.bridge.report import ReconciliationReportGenerator
from app.services.bridge.service import BridgeService
from app.services.bridge.state_machine import NgnPayoutStateMachine

__all__ = [
    "BridgeService",
    "NgnPayoutStateMachine",
    "ReconciliationReportGenerator",
]
