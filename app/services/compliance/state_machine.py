"""Compliance review state machine.

WHY A STATE MACHINE (not ad-hoc flags)
-------------------------------------
Regulators and auditors ask "what was the status at time T, and who moved it?"
A small, explicit set of states with allowed transitions prevents silent
status drift (e.g. jumping from pending to blocked without a recorded path)
and makes manual-review workflows enforceable in code.
"""

from __future__ import annotations

from app.core.enums import ComplianceState


class InvalidComplianceTransition(ValueError):
    """Raised when a transition is not allowed by policy."""


# Normative transition table
ALLOWED_TRANSITIONS: dict[ComplianceState, frozenset[ComplianceState]] = {
    ComplianceState.PENDING_REVIEW: frozenset(
        {
            ComplianceState.CLEARED,
            ComplianceState.FLAGGED,
            ComplianceState.BLOCKED,  # auto-block threshold only
        }
    ),
    ComplianceState.FLAGGED: frozenset(
        {
            ComplianceState.MANUAL_REVIEW,
            # Allow direct clear/block from flagged for low-friction ops,
            # but preferred path is manual_review (admin UI enforces prefer)
            ComplianceState.CLEARED,
            ComplianceState.BLOCKED,
        }
    ),
    ComplianceState.MANUAL_REVIEW: frozenset(
        {
            ComplianceState.CLEARED,
            ComplianceState.BLOCKED,
        }
    ),
    # Terminal
    ComplianceState.CLEARED: frozenset(),
    ComplianceState.BLOCKED: frozenset(),
}


class ComplianceStateMachine:
    """Validates and describes compliance_state transitions."""

    TERMINAL = frozenset({ComplianceState.CLEARED, ComplianceState.BLOCKED})

    @classmethod
    def parse(cls, value: str | ComplianceState) -> ComplianceState:
        if isinstance(value, ComplianceState):
            return value
        return ComplianceState(value)

    @classmethod
    def is_terminal(cls, state: str | ComplianceState) -> bool:
        return cls.parse(state) in cls.TERMINAL

    @classmethod
    def allows_settlement(cls, state: str | ComplianceState) -> bool:
        """Only CLEARED providers/subjects may authorize settlement under strict policy."""
        return cls.parse(state) == ComplianceState.CLEARED

    @classmethod
    def can_transition(
        cls,
        current: str | ComplianceState,
        target: str | ComplianceState,
    ) -> bool:
        cur = cls.parse(current)
        tgt = cls.parse(target)
        if cur == tgt:
            return True
        return tgt in ALLOWED_TRANSITIONS.get(cur, frozenset())

    @classmethod
    def transition(
        cls,
        current: str | ComplianceState,
        target: str | ComplianceState,
        *,
        reason: str,
        actor: str,
    ) -> ComplianceState:
        """Return the new state or raise InvalidComplianceTransition.

        ``reason`` and ``actor`` are required for audit callers (not stored here).
        """
        if not reason or not actor:
            raise InvalidComplianceTransition("reason and actor are required for transitions")
        cur = cls.parse(current)
        tgt = cls.parse(target)
        if cur == tgt:
            return cur
        if not cls.can_transition(cur, tgt):
            raise InvalidComplianceTransition(
                f"Illegal compliance transition {cur.value} → {tgt.value} "
                f"(actor={actor!r}, reason={reason!r})"
            )
        return tgt

    @classmethod
    def allowed_targets(cls, current: str | ComplianceState) -> list[str]:
        cur = cls.parse(current)
        return sorted(s.value for s in ALLOWED_TRANSITIONS.get(cur, frozenset()))
