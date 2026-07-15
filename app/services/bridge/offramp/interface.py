"""Off-ramp provider interface — orchestration only, not a money transmitter.

Real adapters will call a licensed Nigerian payment institution / off-ramp.
This interface deliberately excludes custody: we request a payout and record
the partner's reference; we never invent bank settlement ourselves.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any


class OffRampStatus(StrEnum):
    ACCEPTED = "accepted"  # partner accepted; may still be processing
    COMPLETED = "completed"  # NGN delivered
    FAILED = "failed"  # failed; safe to retry per partner rules
    DELAYED = "delayed"  # accepted but not yet final


@dataclass
class FxQuote:
    """Exchange rate used for conversion (NGN per 1 USDC)."""

    usdc_amount: Decimal
    ngn_amount: Decimal
    rate: Decimal  # NGN per USDC
    rate_timestamp: datetime
    source: str
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_mock(self) -> bool:
        return bool(self.raw.get("_mock", False))


@dataclass
class OffRampResult:
    status: OffRampStatus
    provider_code: str
    reference_id: str
    quote: FxQuote | None = None
    error: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_mock(self) -> bool:
        return bool(self.raw.get("_mock", False))


class OffRampProvider(ABC):
    """Submit and (optionally) poll NGN payouts via a licensed partner."""

    @property
    @abstractmethod
    def code(self) -> str:
        ...

    @abstractmethod
    async def get_fx_quote(self, usdc_amount: Decimal) -> FxQuote:
        """Obtain rate for this conversion moment (recorded on the payout)."""

    @abstractmethod
    async def submit_payout(
        self,
        *,
        usdc_amount: Decimal,
        destination_ref: str,
        account_name: str | None,
        idempotency_key: str,
        metadata: dict[str, Any] | None = None,
    ) -> OffRampResult:
        """Request NGN payout. Must be idempotent on idempotency_key."""

    @abstractmethod
    async def get_payout_status(self, reference_id: str) -> OffRampResult:
        """Poll partner for final status (complete / failed / delayed)."""
