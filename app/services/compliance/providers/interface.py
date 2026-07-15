"""Pluggable interfaces for identity and sanctions providers.

WHY PLUGGABLE PROVIDERS
-----------------------
BVN/NIN resolution and sanctions list screening are licensed, regulated
integrations. Vendor choice (Flutterwave/Monnify-class BVN APIs,
ComplyAdvantage / local Nigerian AML vendors, etc.) will change with
contracts and counsel guidance. The rest of the compliance engine must not
be rewritten when a vendor is swapped — only an adapter implementing these
interfaces.

REAL PROVIDERS ARE NOT WIRED YET
--------------------------------
Call sites use mock implementations that return clearly labelled stub
payloads. Do not add production API keys or live list queries until legal
review is complete.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class BusinessIdentityResult:
    """Outcome of a business / entity identity verification request.

    For individuals, future adapters may map BVN/NIN — not used in mocks
    for live PII.
    """

    provider_code: str
    matched: bool
    reference_id: str
    legal_name: str | None = None
    registration_ref: str | None = None
    jurisdiction: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    @property
    def is_mock(self) -> bool:
        return bool(self.raw.get("_mock", False))


@dataclass
class SanctionsHit:
    list_name: str
    match_score: float
    matched_name: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScreeningResult:
    """Outcome of sanctions / PEP / adverse-media style screening."""

    provider_code: str
    cleared: bool
    reference_id: str
    hits: list[SanctionsHit] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    @property
    def is_mock(self) -> bool:
        return bool(self.raw.get("_mock", False))


class IdentityVerificationProvider(ABC):
    """Verify that a business (or future individual) identity is genuine.

    Future real adapters might call:
      - CAC business registry lookups
      - BVN/NIN APIs for beneficial owners (with consent + NDPA controls)
    """

    @property
    @abstractmethod
    def code(self) -> str:
        """Stable vendor code stored on ComplianceCheck.screening_provider."""

    @abstractmethod
    async def verify_business(
        self,
        *,
        legal_name: str,
        registration_ref: str | None,
        jurisdiction: str = "NG",
        extra: dict[str, Any] | None = None,
    ) -> BusinessIdentityResult:
        ...


class SanctionsScreeningProvider(ABC):
    """Screen an entity name against sanctions / PEP / watchlists.

    Future real adapters might call ComplyAdvantage, Dow Jones, or a
    Nigerian-focused AML vendor. Fail-closed behaviour is a policy choice
    enforced by ComplianceService, not by this interface alone.
    """

    @property
    @abstractmethod
    def code(self) -> str:
        ...

    @abstractmethod
    async def screen_entity(
        self,
        *,
        name: str,
        jurisdiction: str = "NG",
        entity_type: str = "organization",
        extra: dict[str, Any] | None = None,
    ) -> ScreeningResult:
        ...
