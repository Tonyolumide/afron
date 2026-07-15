"""MOCK NGN off-ramp — NOT a real bank transfer.

=============================================================================
STUB ONLY. Wire a licensed Nigerian off-ramp partner later.
Every quote/result includes raw._mock = True for audit clarity.
=============================================================================
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from app.services.bridge.offramp.interface import (
    FxQuote,
    OffRampProvider,
    OffRampResult,
    OffRampStatus,
)


class MockOffRampProvider(OffRampProvider):
    """Configurable mock: mode in {success, fail, delayed}."""

    def __init__(
        self,
        mode: str = "success",
        *,
        rate_ngn_per_usdc: Decimal | None = None,
    ) -> None:
        if mode not in {"success", "fail", "delayed"}:
            raise ValueError(f"Invalid mock off-ramp mode: {mode}")
        self._mode = mode
        self._rate = rate_ngn_per_usdc or Decimal("1600.00")
        # idempotency_key → result
        self._store: dict[str, OffRampResult] = {}
        self._by_ref: dict[str, OffRampResult] = {}

    @property
    def code(self) -> str:
        return "mock_offramp"

    async def get_fx_quote(self, usdc_amount: Decimal) -> FxQuote:
        rate = self._rate
        ngn = (usdc_amount * rate).quantize(Decimal("0.01"))
        return FxQuote(
            usdc_amount=usdc_amount,
            ngn_amount=ngn,
            rate=rate,
            rate_timestamp=datetime.now(UTC),
            source="mock_fx_oracle",
            raw={
                "_mock": True,
                "_warning": "STUB FX — not a live market rate",
                "rate_ngn_per_usdc": str(rate),
            },
        )

    async def submit_payout(
        self,
        *,
        usdc_amount: Decimal,
        destination_ref: str,
        account_name: str | None,
        idempotency_key: str,
        metadata: dict[str, Any] | None = None,
    ) -> OffRampResult:
        if idempotency_key in self._store:
            return self._store[idempotency_key]

        # Fixture: destination containing FAIL forces failure
        force_fail = "FAIL" in (destination_ref or "").upper()
        force_delay = "DELAY" in (destination_ref or "").upper()
        quote = await self.get_fx_quote(usdc_amount)
        ref = f"MOCK-NGN-{uuid4().hex[:12].upper()}"

        if force_fail or self._mode == "fail":
            result = OffRampResult(
                status=OffRampStatus.FAILED,
                provider_code=self.code,
                reference_id=ref,
                quote=quote,
                error="mock_offramp_rejected",
                raw={
                    "_mock": True,
                    "_warning": "STUB — no real NGN left the building",
                    "mode": "fail",
                    "destination_ref": destination_ref,
                    "account_name": account_name,
                    "metadata": metadata or {},
                },
            )
        elif force_delay or self._mode == "delayed":
            result = OffRampResult(
                status=OffRampStatus.DELAYED,
                provider_code=self.code,
                reference_id=ref,
                quote=quote,
                raw={
                    "_mock": True,
                    "_warning": "STUB — delayed fixture",
                    "mode": "delayed",
                    "destination_ref": destination_ref,
                    "metadata": metadata or {},
                },
            )
        else:
            result = OffRampResult(
                status=OffRampStatus.COMPLETED,
                provider_code=self.code,
                reference_id=ref,
                quote=quote,
                raw={
                    "_mock": True,
                    "_warning": "STUB — simulated NGN success",
                    "mode": "success",
                    "destination_ref": destination_ref,
                    "account_name": account_name,
                    "metadata": metadata or {},
                },
            )

        self._store[idempotency_key] = result
        self._by_ref[ref] = result
        return result

    async def get_payout_status(self, reference_id: str) -> OffRampResult:
        if reference_id in self._by_ref:
            return self._by_ref[reference_id]
        return OffRampResult(
            status=OffRampStatus.FAILED,
            provider_code=self.code,
            reference_id=reference_id,
            error="mock_unknown_reference",
            raw={"_mock": True},
        )
