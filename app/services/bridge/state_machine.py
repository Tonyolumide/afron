"""NGN payout state machine — funds must never sit in an ambiguous state.

Failure model (explicit):
  USDC has already settled on-chain. If the NGN off-ramp fails or delays,
  the USDC remains accounted for on the Transaction + NgnPayoutSource link.
  The payout moves to ngn_payout_failed_retry with retry_count and next_retry_at.
  It never "disappears": either complete, pending, or failed_retry (ops-visible).
"""

from __future__ import annotations

from app.core.enums import NgnPayoutState


class InvalidNgnPayoutTransition(ValueError):
    pass


ALLOWED_TRANSITIONS: dict[NgnPayoutState, frozenset[NgnPayoutState]] = {
    NgnPayoutState.SETTLED_USDC: frozenset(
        {
            NgnPayoutState.NGN_PAYOUT_PENDING,
            # Remain settled_usdc when preference is hold_usdc (no transition needed)
        }
    ),
    NgnPayoutState.NGN_PAYOUT_PENDING: frozenset(
        {
            NgnPayoutState.NGN_PAYOUT_COMPLETE,
            NgnPayoutState.NGN_PAYOUT_FAILED_RETRY,
        }
    ),
    NgnPayoutState.NGN_PAYOUT_FAILED_RETRY: frozenset(
        {
            NgnPayoutState.NGN_PAYOUT_PENDING,  # explicit retry
        }
    ),
    NgnPayoutState.NGN_PAYOUT_COMPLETE: frozenset(),  # terminal
}


class NgnPayoutStateMachine:
    TERMINAL = frozenset({NgnPayoutState.NGN_PAYOUT_COMPLETE})

    @classmethod
    def parse(cls, value: str | NgnPayoutState) -> NgnPayoutState:
        if isinstance(value, NgnPayoutState):
            return value
        return NgnPayoutState(value)

    @classmethod
    def is_terminal(cls, state: str | NgnPayoutState) -> bool:
        return cls.parse(state) in cls.TERMINAL

    @classmethod
    def can_transition(
        cls,
        current: str | NgnPayoutState,
        target: str | NgnPayoutState,
    ) -> bool:
        cur = cls.parse(current)
        tgt = cls.parse(target)
        if cur == tgt:
            return True
        return tgt in ALLOWED_TRANSITIONS.get(cur, frozenset())

    @classmethod
    def transition(
        cls,
        current: str | NgnPayoutState,
        target: str | NgnPayoutState,
        *,
        reason: str,
        actor: str,
    ) -> NgnPayoutState:
        if not reason or not actor:
            raise InvalidNgnPayoutTransition("reason and actor are required")
        cur = cls.parse(current)
        tgt = cls.parse(target)
        if cur == tgt:
            return cur
        if not cls.can_transition(cur, tgt):
            raise InvalidNgnPayoutTransition(
                f"Illegal NGN payout transition {cur.value} → {tgt.value} "
                f"(actor={actor!r}, reason={reason!r})"
            )
        return tgt

    @classmethod
    def allowed_targets(cls, current: str | NgnPayoutState) -> list[str]:
        cur = cls.parse(current)
        return sorted(s.value for s in ALLOWED_TRANSITIONS.get(cur, frozenset()))
