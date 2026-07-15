"""Shared enumerations used by models and schemas."""

from enum import StrEnum


class EntityStatus(StrEnum):
    """Reusable status pattern across models.

    pending    — accepted / in progress
    completed  — successful terminal state
    failed     — unsuccessful terminal state
    flagged    — needs human review / elevated risk
    """

    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    FLAGGED = "flagged"


class ComplianceState(StrEnum):
    """Explicit compliance review state machine.

    Flow (normative):
        pending_review → cleared
        pending_review → flagged → manual_review → cleared
        pending_review → flagged → manual_review → blocked
        pending_review → blocked   (auto-block threshold only)

    Terminal: cleared, blocked.
    Non-terminal: pending_review, flagged, manual_review.
    """

    PENDING_REVIEW = "pending_review"
    CLEARED = "cleared"
    FLAGGED = "flagged"
    MANUAL_REVIEW = "manual_review"
    BLOCKED = "blocked"


class ComplianceCheckType(StrEnum):
    """Kinds of compliance evaluation we run."""

    PROVIDER_ONBOARDING = "provider_onboarding"
    TRANSACTION_PATTERN = "transaction_pattern"
    # Reserved for future real-time composite gates
    COMPOSITE = "composite"


class ComplianceDecision(StrEnum):
    """Machine outcome of a check (maps into state transitions)."""

    PASS = "pass"
    FAIL = "fail"
    REVIEW = "review"
    TIMEOUT = "timeout"
    ERROR = "error"


class SettlementPreference(StrEnum):
    """Provider preference for value after USDC x402 settlement confirms.

    hold_usdc         — keep USDC; no NGN off-ramp
    auto_convert_ngn  — after USDC confirms, orchestrate NGN payout
    """

    HOLD_USDC = "hold_usdc"
    AUTO_CONVERT_NGN = "auto_convert_ngn"


class NgnPayoutState(StrEnum):
    """NGN bridge payout state machine (never leave funds ambiguous).

    Normative flow:
        settled_usdc
            → (hold preference: remain here; USDC is the terminal form)
            → ngn_payout_pending
                → ngn_payout_complete
                → ngn_payout_failed_retry → ngn_payout_pending (retry)
                → ngn_payout_failed_retry (exhausted retries; ops intervention)

    Invariant: every NGN movement is tied to one or more USDC Transaction rows
    with a recorded FX rate and timestamps.
    """

    SETTLED_USDC = "settled_usdc"
    NGN_PAYOUT_PENDING = "ngn_payout_pending"
    NGN_PAYOUT_COMPLETE = "ngn_payout_complete"
    NGN_PAYOUT_FAILED_RETRY = "ngn_payout_failed_retry"


class ProviderCategory(StrEnum):
    """Directory taxonomy for agent-payable data/service providers."""

    FX_DATA = "fx_data"
    CREDIT_SCORING = "credit_scoring"
    LOGISTICS_QUOTES = "logistics_quotes"
    MARKET_DATA = "market_data"
    IDENTITY_KYC = "identity_kyc"
    PAYMENTS_RAILS = "payments_rails"
    OTHER = "other"
