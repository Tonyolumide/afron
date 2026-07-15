"""MOCK sanctions / PEP screening — NOT a real watchlist query.

=============================================================================
STUB ONLY — FOR DESIGN / DEMO / TEST
Do not connect ComplyAdvantage or any live sanctions API until counsel
approves list licensing, retention, and false-positive handling.
Responses always include raw._mock = True.
=============================================================================
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from app.services.compliance.providers.interface import (
    SanctionsHit,
    SanctionsScreeningProvider,
    ScreeningResult,
)

# Names that force a mock hit (uppercase contains)
MOCK_SANCTIONS_MARKERS = ("SANCTIONED_ENTITY", "OFAC_TEST_FIXTURE")


class MockSanctionsProvider(SanctionsScreeningProvider):
    def __init__(self, mode: str = "pass") -> None:
        if mode not in {"pass", "fail", "review"}:
            raise ValueError(f"Invalid mock sanctions mode: {mode}")
        self._mode = mode

    @property
    def code(self) -> str:
        return "mock_sanctions"

    async def screen_entity(
        self,
        *,
        name: str,
        jurisdiction: str = "NG",
        entity_type: str = "organization",
        extra: dict[str, Any] | None = None,
    ) -> ScreeningResult:
        ref = f"MOCK-SAN-{uuid4().hex[:12]}"
        upper = (name or "").upper()
        force_hit = any(m in upper for m in MOCK_SANCTIONS_MARKERS)

        if force_hit or self._mode == "fail":
            hit = SanctionsHit(
                list_name="MOCK_WATCHLIST",
                match_score=0.97,
                matched_name=name,
                details={
                    "_mock": True,
                    "list": "stub-sdn-equivalent",
                    "note": "Fixture hit for testing — not a real sanctions match",
                },
            )
            return ScreeningResult(
                provider_code=self.code,
                cleared=False,
                reference_id=ref,
                hits=[hit],
                raw={
                    "_mock": True,
                    "_warning": "STUB RESPONSE — not a real sanctions screening",
                    "mode": "fail",
                    "jurisdiction": jurisdiction,
                    "entity_type": entity_type,
                    "extra": extra or {},
                },
            )

        if self._mode == "review":
            hit = SanctionsHit(
                list_name="MOCK_PEP_AMBIGUOUS",
                match_score=0.55,
                matched_name=name,
                details={"_mock": True, "note": "Ambiguous PEP-like fixture"},
            )
            return ScreeningResult(
                provider_code=self.code,
                cleared=False,
                reference_id=ref,
                hits=[hit],
                raw={
                    "_mock": True,
                    "_warning": "STUB RESPONSE — not a real sanctions screening",
                    "mode": "review",
                    "extra": extra or {},
                },
            )

        return ScreeningResult(
            provider_code=self.code,
            cleared=True,
            reference_id=ref,
            hits=[],
            raw={
                "_mock": True,
                "_warning": "STUB RESPONSE — not a real sanctions screening",
                "mode": "pass",
                "jurisdiction": jurisdiction,
                "entity_type": entity_type,
                "extra": extra or {},
            },
        )
