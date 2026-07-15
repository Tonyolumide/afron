"""Pluggable NGN off-ramp adapters (licensed partners — mock until contracted)."""

from app.services.bridge.offramp.interface import (
    FxQuote,
    OffRampProvider,
    OffRampResult,
    OffRampStatus,
)
from app.services.bridge.offramp.mock import MockOffRampProvider

__all__ = [
    "FxQuote",
    "MockOffRampProvider",
    "OffRampProvider",
    "OffRampResult",
    "OffRampStatus",
]
