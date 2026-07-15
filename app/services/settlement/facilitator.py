"""x402 facilitator: verify + settle payment payloads.

We act as facilitator for onboarded provider partners (server-side flow).
For tests, MockFacilitator never touches a real chain.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Any

from eth_utils import to_checksum_address

from app.core.logging import get_logger
from app.services.settlement.chains.interface import ChainAdapter
from app.services.settlement.protocol import (
    PaymentAccept,
    PaymentPayload,
    SettlementResponse,
    VerifyResponse,
    decode_payment_payload,
    payload_hash,
)

logger = get_logger(__name__)


class Facilitator(ABC):
    @abstractmethod
    async def verify(
        self,
        payment_payload: PaymentPayload | dict[str, Any],
        payment_requirements: PaymentAccept | dict[str, Any],
    ) -> VerifyResponse:
        ...

    @abstractmethod
    async def settle(
        self,
        payment_payload: PaymentPayload | dict[str, Any],
        payment_requirements: PaymentAccept | dict[str, Any],
    ) -> SettlementResponse:
        ...


def _as_payload(payment_payload: PaymentPayload | dict[str, Any]) -> PaymentPayload:
    if isinstance(payment_payload, PaymentPayload):
        return payment_payload
    return PaymentPayload.model_validate(payment_payload)


def _as_requirements(req: PaymentAccept | dict[str, Any]) -> PaymentAccept:
    if isinstance(req, PaymentAccept):
        return req
    return PaymentAccept.model_validate(req)


def _requirements_match(accepted: PaymentAccept, required: PaymentAccept) -> str | None:
    """Return invalid reason or None if match."""
    if accepted.scheme != required.scheme:
        return f"scheme_mismatch:{accepted.scheme}!={required.scheme}"
    if not (
        accepted.network == required.network
        or accepted.network.lower() == required.network.lower()
    ):
        return f"network_mismatch:{accepted.network}!={required.network}"
    if to_checksum_address(accepted.asset) != to_checksum_address(required.asset):
        return "asset_mismatch"
    if to_checksum_address(accepted.pay_to) != to_checksum_address(required.pay_to):
        return "pay_to_mismatch"
    # exact scheme: amounts must match exactly
    if accepted.atomic_amount() != required.atomic_amount():
        return (
            f"amount_mismatch:{accepted.atomic_amount()}!={required.atomic_amount()}"
        )
    return None


class LocalFacilitator(Facilitator):
    """Self-hosted facilitator using a ChainAdapter for EIP-3009 verification.

    Settlement:
      - If `submit_onchain=False` (default in dev/tests), returns a synthetic
        confirmation after cryptographic verification (no gas, no mainnet).
      - If `submit_onchain=True` and facilitator private key + RPC are set,
        submits transferWithAuthorization via web3.py.
    """

    def __init__(
        self,
        adapter: ChainAdapter,
        *,
        submit_onchain: bool = False,
        facilitator_private_key: str | None = None,
        settlement_cache: dict[str, SettlementResponse] | None = None,
    ) -> None:
        self._adapter = adapter
        self._submit_onchain = submit_onchain
        self._facilitator_key = facilitator_private_key
        # Idempotency / duplicate settlement protection (payload hash → result)
        self._cache: dict[str, SettlementResponse] = settlement_cache or {}

    async def verify(
        self,
        payment_payload: PaymentPayload | dict[str, Any],
        payment_requirements: PaymentAccept | dict[str, Any],
    ) -> VerifyResponse:
        payload = _as_payload(payment_payload)
        required = _as_requirements(payment_requirements)

        if not self._adapter.matches_network(payload.accepted.network):
            return VerifyResponse(
                isValid=False,
                invalidReason=f"unsupported_network:{payload.accepted.network}",
            )

        mismatch = _requirements_match(payload.accepted, required)
        if mismatch:
            return VerifyResponse(isValid=False, invalidReason=mismatch)

        auth = payload.payload.authorization
        now = int(time.time())
        if now < int(auth.valid_after):
            return VerifyResponse(isValid=False, invalidReason="authorization_not_yet_valid")
        if now > int(auth.valid_before):
            return VerifyResponse(isValid=False, invalidReason="authorization_expired")

        if auth.value != required.atomic_amount():
            return VerifyResponse(
                isValid=False,
                invalidReason=f"auth_value_mismatch:{auth.value}!={required.atomic_amount()}",
            )
        if to_checksum_address(auth.to) != to_checksum_address(required.pay_to):
            return VerifyResponse(isValid=False, invalidReason="auth_to_mismatch")

        try:
            payer = self._adapter.verify_signature(
                signature=payload.payload.signature,
                authorization=auth.model_dump_protocol(),
            )
        except Exception as exc:
            logger.warning("facilitator_verify_sig_failed", error=str(exc))
            return VerifyResponse(isValid=False, invalidReason=f"invalid_signature:{exc}")

        if to_checksum_address(payer) != to_checksum_address(auth.from_address):
            return VerifyResponse(isValid=False, invalidReason="payer_mismatch")

        return VerifyResponse(isValid=True, payer=payer)

    async def settle(
        self,
        payment_payload: PaymentPayload | dict[str, Any],
        payment_requirements: PaymentAccept | dict[str, Any],
    ) -> SettlementResponse:
        payload = _as_payload(payment_payload)
        required = _as_requirements(payment_requirements)
        key = payload_hash(payload)

        if key in self._cache:
            logger.info("facilitator_duplicate_settlement", payload_hash=key)
            return self._cache[key]

        verified = await self.verify(payload, required)
        if not verified.is_valid:
            resp = SettlementResponse(
                success=False,
                network=required.network,
                error_reason=verified.invalid_reason,
            )
            # Do not cache hard failures that might be retryable after clock skew fixes
            if verified.invalid_reason and "expired" not in (verified.invalid_reason or ""):
                self._cache[key] = resp
            return resp

        tx_hash: str | None = None
        if self._submit_onchain and self._facilitator_key:
            tx_hash = await self._submit_transfer(payload)
        else:
            # Simulated settlement (testnet/dev) — deterministic pseudo hash
            tx_hash = "0x" + key[:64]

        resp = SettlementResponse(
            success=True,
            transaction=tx_hash,
            network=required.network,
            payer=verified.payer,
        )
        self._cache[key] = resp
        return resp

    async def _submit_transfer(self, payload: PaymentPayload) -> str:
        """Submit transferWithAuthorization on-chain. Used only when explicitly enabled."""
        from eth_account import Account

        adapter = self._adapter
        build = getattr(adapter, "build_transfer_with_authorization_tx", None)
        if build is None:
            raise RuntimeError("Adapter does not support on-chain settlement")

        account = Account.from_key(self._facilitator_key)
        tx = build(
            authorization=payload.payload.authorization.model_dump_protocol(),
            signature=payload.payload.signature,
            from_facilitator=account.address,
        )
        w3 = adapter.get_web3()  # type: ignore[attr-defined]
        signed = account.sign_transaction(tx)
        tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
        return receipt.transactionHash.hex()


class MockFacilitator(Facilitator):
    """In-memory facilitator for integration tests — never hits chain or mainnet."""

    def __init__(
        self,
        *,
        always_valid: bool = True,
        settle_tx_hash: str = "0x" + "ab" * 32,
        adapter: ChainAdapter | None = None,
    ) -> None:
        self.always_valid = always_valid
        self.settle_tx_hash = settle_tx_hash
        self.adapter = adapter
        self.verify_calls: list[dict[str, Any]] = []
        self.settle_calls: list[dict[str, Any]] = []
        self._cache: dict[str, SettlementResponse] = {}

    async def verify(
        self,
        payment_payload: PaymentPayload | dict[str, Any],
        payment_requirements: PaymentAccept | dict[str, Any],
    ) -> VerifyResponse:
        payload = _as_payload(payment_payload)
        required = _as_requirements(payment_requirements)
        self.verify_calls.append(
            {
                "payload": payload.model_dump_protocol(),
                "requirements": required.model_dump_protocol(),
            }
        )
        if not self.always_valid:
            return VerifyResponse(isValid=False, invalidReason="mock_invalid")

        if self.adapter is not None:
            # Cryptographically verify when adapter provided
            local = LocalFacilitator(self.adapter, submit_onchain=False)
            return await local.verify(payload, required)

        payer = payload.payload.authorization.from_address
        return VerifyResponse(isValid=True, payer=payer)

    async def settle(
        self,
        payment_payload: PaymentPayload | dict[str, Any],
        payment_requirements: PaymentAccept | dict[str, Any],
    ) -> SettlementResponse:
        payload = _as_payload(payment_payload)
        required = _as_requirements(payment_requirements)
        key = payload_hash(payload)
        self.settle_calls.append(
            {
                "payload": payload.model_dump_protocol(),
                "requirements": required.model_dump_protocol(),
                "payload_hash": key,
            }
        )
        if key in self._cache:
            return self._cache[key]

        verified = await self.verify(payload, required)
        if not verified.is_valid:
            resp = SettlementResponse(
                success=False,
                network=required.network,
                error_reason=verified.invalid_reason,
            )
            self._cache[key] = resp
            return resp

        resp = SettlementResponse(
            success=True,
            transaction=self.settle_tx_hash,
            network=required.network,
            payer=verified.payer,
        )
        self._cache[key] = resp
        return resp


class HTTPFacilitatorClient(Facilitator):
    """Remote facilitator via HTTP POST /verify and /settle."""

    def __init__(self, base_url: str, http_client: Any | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = http_client

    async def _http(self) -> Any:
        if self._client is not None:
            return self._client
        import httpx

        return httpx.AsyncClient(timeout=60.0)

    async def verify(
        self,
        payment_payload: PaymentPayload | dict[str, Any],
        payment_requirements: PaymentAccept | dict[str, Any],
    ) -> VerifyResponse:
        payload = _as_payload(payment_payload)
        required = _as_requirements(payment_requirements)
        client = await self._http()
        owns = self._client is None
        try:
            resp = await client.post(
                f"{self.base_url}/verify",
                json={
                    "x402Version": 2,
                    "paymentPayload": payload.model_dump_protocol(),
                    "paymentRequirements": required.model_dump_protocol(),
                },
            )
            resp.raise_for_status()
            return VerifyResponse.model_validate(resp.json())
        finally:
            if owns:
                await client.aclose()

    async def settle(
        self,
        payment_payload: PaymentPayload | dict[str, Any],
        payment_requirements: PaymentAccept | dict[str, Any],
    ) -> SettlementResponse:
        payload = _as_payload(payment_payload)
        required = _as_requirements(payment_requirements)
        client = await self._http()
        owns = self._client is None
        try:
            resp = await client.post(
                f"{self.base_url}/settle",
                json={
                    "x402Version": 2,
                    "paymentPayload": payload.model_dump_protocol(),
                    "paymentRequirements": required.model_dump_protocol(),
                },
            )
            resp.raise_for_status()
            return SettlementResponse.model_validate(resp.json())
        finally:
            if owns:
                await client.aclose()
