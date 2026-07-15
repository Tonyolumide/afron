"""Base (EVM) chain adapter — EIP-3009 USDC transferWithAuthorization via web3.py.

DEFAULT: Base Sepolia testnet (eip155:84532) — safe for development.

---------------------------------------------------------------------------
MAINNET SWAP POINT
---------------------------------------------------------------------------
To use Base mainnet USDC (real funds), set environment variables:

  X402_NETWORK=eip155:8453
  X402_USDC_ADDRESS=0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913
  X402_RPC_URL=https://mainnet.base.org   # or your provider
  X402_CHAIN_ID=8453

Do NOT use mainnet keys or funds in automated tests.
---------------------------------------------------------------------------
"""

from __future__ import annotations

import os
import secrets
import time
from typing import Any

from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_utils import to_checksum_address

from app.services.settlement.chains.interface import (
    ChainAdapter,
    SignedPaymentAuthorization,
    TokenConfig,
)

# Base Sepolia (testnet) — default for all non-prod environments
BASE_SEPOLIA_CHAIN_ID = 84532
BASE_SEPOLIA_CAIP2 = "eip155:84532"
BASE_SEPOLIA_USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
BASE_SEPOLIA_RPC = "https://sepolia.base.org"

# Base mainnet — only via explicit env (see MAINNET SWAP POINT above)
BASE_MAINNET_CHAIN_ID = 8453
BASE_MAINNET_CAIP2 = "eip155:8453"
BASE_MAINNET_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"

# EIP-3009 transferWithAuthorization typehash structure
EIP3009_TYPES: dict[str, Any] = {
    "TransferWithAuthorization": [
        {"name": "from", "type": "address"},
        {"name": "to", "type": "address"},
        {"name": "value", "type": "uint256"},
        {"name": "validAfter", "type": "uint256"},
        {"name": "validBefore", "type": "uint256"},
        {"name": "nonce", "type": "bytes32"},
    ],
}

# Minimal ERC-20 + EIP-3009 ABI for settlement (transferWithAuthorization)
EIP3009_ABI = [
    {
        "name": "transferWithAuthorization",
        "type": "function",
        "stateMutability": "nonpayable",
        "inputs": [
            {"name": "from", "type": "address"},
            {"name": "to", "type": "address"},
            {"name": "value", "type": "uint256"},
            {"name": "validAfter", "type": "uint256"},
            {"name": "validBefore", "type": "uint256"},
            {"name": "nonce", "type": "bytes32"},
            {"name": "v", "type": "uint8"},
            {"name": "r", "type": "bytes32"},
            {"name": "s", "type": "bytes32"},
        ],
        "outputs": [],
    },
    {
        "name": "balanceOf",
        "type": "function",
        "stateMutability": "view",
        "inputs": [{"name": "account", "type": "address"}],
        "outputs": [{"name": "", "type": "uint256"}],
    },
    {
        "name": "authorizationState",
        "type": "function",
        "stateMutability": "view",
        "inputs": [
            {"name": "authorizer", "type": "address"},
            {"name": "nonce", "type": "bytes32"},
        ],
        "outputs": [{"name": "", "type": "bool"}],
    },
]


def _default_network_from_env() -> tuple[int, str, str, str]:
    """Return (chain_id, caip2, usdc, rpc). Defaults to Base Sepolia testnet."""
    network = os.environ.get("X402_NETWORK", BASE_SEPOLIA_CAIP2)
    if network in (BASE_MAINNET_CAIP2, "base", "eip155:8453"):
        # MAINNET — real funds. Only when explicitly configured.
        chain_id = int(os.environ.get("X402_CHAIN_ID", str(BASE_MAINNET_CHAIN_ID)))
        usdc = os.environ.get("X402_USDC_ADDRESS", BASE_MAINNET_USDC)
        rpc = os.environ.get("X402_RPC_URL", "https://mainnet.base.org")
        return chain_id, BASE_MAINNET_CAIP2, usdc, rpc

    chain_id = int(os.environ.get("X402_CHAIN_ID", str(BASE_SEPOLIA_CHAIN_ID)))
    usdc = os.environ.get("X402_USDC_ADDRESS", BASE_SEPOLIA_USDC)
    rpc = os.environ.get("X402_RPC_URL", BASE_SEPOLIA_RPC)
    return chain_id, BASE_SEPOLIA_CAIP2, usdc, rpc


class BaseEvmChainAdapter(ChainAdapter):
    """EIP-3009 exact payments on Base (primary x402 EVM chain)."""

    def __init__(
        self,
        *,
        chain_id: int | None = None,
        network_id: str | None = None,
        usdc_address: str | None = None,
        rpc_url: str | None = None,
        web3: Any | None = None,
    ) -> None:
        env_chain, env_net, env_usdc, env_rpc = _default_network_from_env()
        self._chain_id = chain_id if chain_id is not None else env_chain
        self._network_id = network_id or env_net
        self._usdc = to_checksum_address(usdc_address or env_usdc)
        self._rpc_url = rpc_url or env_rpc
        self._web3 = web3  # optional; set for on-chain settle
        self._token = TokenConfig(
            symbol="USDC",
            address=self._usdc,
            decimals=6,
            eip712_name=os.environ.get("X402_USDC_EIP712_NAME", "USDC"),
            eip712_version=os.environ.get("X402_USDC_EIP712_VERSION", "2"),
        )

    @property
    def network_id(self) -> str:
        return self._network_id

    @property
    def chain_family(self) -> str:
        return "evm"

    @property
    def chain_id(self) -> int:
        return self._chain_id

    @property
    def default_token(self) -> TokenConfig:
        return self._token

    @property
    def rpc_url(self) -> str:
        return self._rpc_url

    def matches_network(self, network: str) -> bool:
        n = network.lower().strip()
        if n == self._network_id.lower():
            return True
        # Legacy V1 aliases
        if self._chain_id == BASE_SEPOLIA_CHAIN_ID and n in {
            "base-sepolia",
            "base_sepolia",
            f"eip155:{BASE_SEPOLIA_CHAIN_ID}",
        }:
            return True
        if self._chain_id == BASE_MAINNET_CHAIN_ID and n in {
            "base",
            "base-mainnet",
            f"eip155:{BASE_MAINNET_CHAIN_ID}",
        }:
            return True
        return False

    def _domain(self, token: TokenConfig) -> dict[str, Any]:
        return {
            "name": token.eip712_name,
            "version": token.eip712_version,
            "chainId": self._chain_id,
            "verifyingContract": to_checksum_address(token.address),
        }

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
        token = token or self._token
        account = Account.from_key(private_key)
        now = int(time.time())
        valid_after = 0 if valid_after is None else valid_after
        valid_before = (now + 300) if valid_before is None else valid_before
        nonce_bytes = nonce if nonce is not None else secrets.token_bytes(32)
        nonce_hex = "0x" + nonce_bytes.hex()

        from_addr = to_checksum_address(account.address)
        to_addr = to_checksum_address(to_address)
        value = int(amount_atomic)

        message = {
            "from": from_addr,
            "to": to_addr,
            "value": value,
            "validAfter": valid_after,
            "validBefore": valid_before,
            "nonce": nonce_bytes,
        }

        signable = encode_typed_data(
            full_message={
                "types": {
                    "EIP712Domain": [
                        {"name": "name", "type": "string"},
                        {"name": "version", "type": "string"},
                        {"name": "chainId", "type": "uint256"},
                        {"name": "verifyingContract", "type": "address"},
                    ],
                    **EIP3009_TYPES,
                },
                "primaryType": "TransferWithAuthorization",
                "domain": self._domain(token),
                "message": message,
            }
        )
        signed = Account.sign_message(signable, private_key=private_key)
        signature = signed.signature.hex()
        if not signature.startswith("0x"):
            signature = "0x" + signature

        authorization = {
            "from": from_addr,
            "to": to_addr,
            "value": str(value),
            "validAfter": str(valid_after),
            "validBefore": str(valid_before),
            "nonce": nonce_hex,
        }
        return SignedPaymentAuthorization(
            signature=signature,
            authorization=authorization,
            from_address=from_addr,
            to_address=to_addr,
            value=str(value),
            network=self._network_id,
        )

    def verify_signature(
        self,
        *,
        signature: str,
        authorization: dict[str, Any],
        token: TokenConfig | None = None,
    ) -> str:
        token = token or self._token
        nonce_hex = authorization["nonce"]
        if isinstance(nonce_hex, str) and nonce_hex.startswith("0x"):
            nonce_bytes = bytes.fromhex(nonce_hex[2:])
        else:
            nonce_bytes = bytes.fromhex(str(nonce_hex))

        message = {
            "from": to_checksum_address(authorization["from"]),
            "to": to_checksum_address(authorization["to"]),
            "value": int(authorization["value"]),
            "validAfter": int(authorization["validAfter"]),
            "validBefore": int(authorization["validBefore"]),
            "nonce": nonce_bytes,
        }
        signable = encode_typed_data(
            full_message={
                "types": {
                    "EIP712Domain": [
                        {"name": "name", "type": "string"},
                        {"name": "version", "type": "string"},
                        {"name": "chainId", "type": "uint256"},
                        {"name": "verifyingContract", "type": "address"},
                    ],
                    **EIP3009_TYPES,
                },
                "primaryType": "TransferWithAuthorization",
                "domain": self._domain(token),
                "message": message,
            }
        )
        recovered = Account.recover_message(signable, signature=signature)
        expected = to_checksum_address(authorization["from"])
        if to_checksum_address(recovered) != expected:
            raise ValueError(
                f"Signature recovery mismatch: got {recovered}, expected {expected}"
            )
        return expected

    def get_web3(self) -> Any:
        if self._web3 is not None:
            return self._web3
        from web3 import Web3

        self._web3 = Web3(Web3.HTTPProvider(self._rpc_url))
        return self._web3

    def build_transfer_with_authorization_tx(
        self,
        *,
        authorization: dict[str, Any],
        signature: str,
        token: TokenConfig | None = None,
        from_facilitator: str,
    ) -> dict[str, Any]:
        """Build unsigned tx dict for facilitator to submit transferWithAuthorization."""
        token = token or self._token
        w3 = self.get_web3()
        contract = w3.eth.contract(
            address=to_checksum_address(token.address),
            abi=EIP3009_ABI,
        )
        sig = signature[2:] if signature.startswith("0x") else signature
        r = bytes.fromhex(sig[0:64])
        s = bytes.fromhex(sig[64:128])
        v = int(sig[128:130], 16)

        nonce_hex = authorization["nonce"]
        nonce_bytes = bytes.fromhex(
            nonce_hex[2:] if str(nonce_hex).startswith("0x") else str(nonce_hex)
        )

        fn = contract.functions.transferWithAuthorization(
            to_checksum_address(authorization["from"]),
            to_checksum_address(authorization["to"]),
            int(authorization["value"]),
            int(authorization["validAfter"]),
            int(authorization["validBefore"]),
            nonce_bytes,
            v,
            r,
            s,
        )
        return fn.build_transaction(
            {
                "from": to_checksum_address(from_facilitator),
                "nonce": w3.eth.get_transaction_count(
                    to_checksum_address(from_facilitator)
                ),
                "chainId": self._chain_id,
            }
        )


def get_default_base_adapter() -> BaseEvmChainAdapter:
    return BaseEvmChainAdapter()
