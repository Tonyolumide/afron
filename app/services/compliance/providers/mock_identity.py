"""MOCK identity verification — NOT a real BVN/NIN or CAC lookup.

=============================================================================
STUB ONLY — FOR DESIGN / DEMO / TEST
Real identity APIs must not be connected until legal review completes.
Responses always include raw._mock = True so audit trails show the source.
=============================================================================
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from app.services.compliance.providers.interface import (
    BusinessIdentityResult,
    IdentityVerificationProvider,
)


class MockIdentityProvider(IdentityVerificationProvider):
    """Configurable mock: mode in {pass, fail, review}."""

    def __init__(self, mode: str = "pass") -> None:
        if mode not in {"pass", "fail", "review"}:
            raise ValueError(f"Invalid mock identity mode: {mode}")
        self._mode = mode

    @property
    def code(self) -> str:
        return "mock_identity"

    async def verify_business(
        self,
        *,
        legal_name: str,
        registration_ref: str | None,
        jurisdiction: str = "NG",
        extra: dict[str, Any] | None = None,
    ) -> BusinessIdentityResult:
        ref = f"MOCK-ID-{uuid4().hex[:12]}"
        # Deterministic fail hook for tests: names containing "BLOCKED_ENTITY"
        force_fail = "BLOCKED_ENTITY" in (legal_name or "").upper()
        force_review = "REVIEW_ENTITY" in (legal_name or "").upper()

        if force_fail or self._mode == "fail":
            return BusinessIdentityResult(
                provider_code=self.code,
                matched=False,
                reference_id=ref,
                legal_name=legal_name,
                registration_ref=registration_ref,
                jurisdiction=jurisdiction,
                raw={
                    "_mock": True,
                    "_warning": "STUB RESPONSE — not a real identity verification",
                    "mode": "fail",
                    "extra": extra or {},
                },
                error="mock_identity_no_match",
            )

        if force_review or self._mode == "review":
            return BusinessIdentityResult(
                provider_code=self.code,
                matched=True,
                reference_id=ref,
                legal_name=legal_name,
                registration_ref=registration_ref,
                jurisdiction=jurisdiction,
                raw={
                    "_mock": True,
                    "_warning": "STUB RESPONSE — not a real identity verification",
                    "mode": "review",
                    "notes": "Mock partial match — human review recommended",
                    "extra": extra or {},
                },
            )

        return BusinessIdentityResult(
            provider_code=self.code,
            matched=True,
            reference_id=ref,
            legal_name=legal_name,
            registration_ref=registration_ref,
            jurisdiction=jurisdiction,
            raw={
                "_mock": True,
                "_warning": "STUB RESPONSE — not a real identity verification",
                "mode": "pass",
                "extra": extra or {},
            },
        )
