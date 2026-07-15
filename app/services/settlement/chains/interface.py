"""Abstract chain/token interface — Base first; Solana without rewrite later."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TokenConfig:
    symbol: str
    address: str
    decimals: int
    # EIP-712 domain for EIP-3009 (EVM); unused by non-EVM adapters
    eip712_name: str = "USD Coin"
    eip712_version: str = "2"


@dataclass(frozen=True)
class SignedPaymentAuthorization:
    """Chain-agnostic signed authorization used to build PaymentPayload.payload."""

    signature: str
    authorization: dict[str, Any]  # EIP-3009 fields for EVM; other shapes later
    from_address: str
    to_address: str
    value: str
    network: str


class ChainAdapter(ABC):
    """Pluggable settlement adapter.

    Implementations:
      - BaseEvmChainAdapter (EIP-3009 USDC) — primary
      - SolanaAdapter (future) — same interface, different sign/verify
    """

    @property
    @abstractmethod
    def network_id(self) -> str:
        """CAIP-2 network id, e.g. eip155:8453 or solana:mainnet."""

    @property
    @abstractmethod
    def chain_family(self) -> str:
        """evm | solana | ..."""

    @property
    @abstractmethod
    def default_token(self) -> TokenConfig:
        ...

    @abstractmethod
    def sign_exact_payment(
        self,
        *,
        private_key: str,
        to_address: str,
        amount_atomic: str,
        token: TokenConfig | None = None,
        valid_after: int | None = None,
        valid_before: int | None = None,
        nonce: bytes | None = None,
    ) -> SignedPaymentAuthorization:
        """Create a signed authorization for an exact transfer."""

    @abstractmethod
    def verify_signature(
        self,
        *,
        signature: str,
        authorization: dict[str, Any],
        token: TokenConfig | None = None,
    ) -> str:
        """Recover/verify signer address. Raises ValueError if invalid."""

    @abstractmethod
    def matches_network(self, network: str) -> bool:
        """True if this adapter handles the given CAIP-2 / legacy network string."""
