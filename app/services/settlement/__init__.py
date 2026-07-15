"""x402 settlement: client (buyer) and server/facilitator (seller) flows.

Implements x402 V2 protocol headers and EIP-3009 exact scheme on Base.
Chain adapters are pluggable so Solana (and others) can be added later.
"""

from app.services.settlement.client import X402Client
from app.services.settlement.facilitator import LocalFacilitator, MockFacilitator
from app.services.settlement.protocol import (
    HEADER_PAYMENT_REQUIRED,
    HEADER_PAYMENT_RESPONSE,
    HEADER_PAYMENT_SIGNATURE,
)
from app.services.settlement.service import SettlementService

__all__ = [
    "HEADER_PAYMENT_REQUIRED",
    "HEADER_PAYMENT_RESPONSE",
    "HEADER_PAYMENT_SIGNATURE",
    "LocalFacilitator",
    "MockFacilitator",
    "SettlementService",
    "X402Client",
]
