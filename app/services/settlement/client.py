"""x402 client (buyer) flow.

Cycle:
  1. HTTP request to resource
  2. Receive 402 + PAYMENT-REQUIRED (Base64 PaymentRequired)
  3. Select accept entry, sign EIP-3009 USDC authorization
  4. Retry with PAYMENT-SIGNATURE (Base64 PaymentPayload)
  5. Read resource + PAYMENT-RESPONSE
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.logging import get_logger
from app.services.settlement.chains.interface import ChainAdapter
from app.services.settlement.protocol import (
    HEADER_PAYMENT_REQUIRED,
    HEADER_PAYMENT_RESPONSE,
    HEADER_PAYMENT_SIGNATURE,
    ExactEvmPayload,
    EIP3009Authorization,
    PaymentAccept,
    PaymentPayload,
    PaymentRequired,
    ResourceInfo,
    SettlementResponse,
    decode_payment_required,
    decode_settlement_response,
    encode_payment_payload,
    payload_hash,
)

logger = get_logger(__name__)


@dataclass
class X402ClientResult:
    """Outcome of a paid resource fetch."""

    success: bool
    status_code: int
    body: bytes
    headers: dict[str, str]
    payment_required: PaymentRequired | None = None
    payment_payload: PaymentPayload | None = None
    settlement: SettlementResponse | None = None
    payload_hash: str | None = None
    request_at: datetime | None = None
    payment_at: datetime | None = None
    confirmed_at: datetime | None = None
    error: str | None = None
    raw_payment_payload: dict[str, Any] | None = None


@dataclass
class X402Client:
    """Programmatic buyer for x402-protected HTTP resources."""

    adapter: ChainAdapter
    private_key: str
    http_client: httpx.AsyncClient | None = None
    preferred_network: str | None = None
    timeout_seconds: float = 60.0
    _owns_client: bool = field(default=False, init=False, repr=False)

    async def _client(self) -> httpx.AsyncClient:
        if self.http_client is not None:
            return self.http_client
        self.http_client = httpx.AsyncClient(timeout=self.timeout_seconds)
        self._owns_client = True
        return self.http_client

    async def aclose(self) -> None:
        if self._owns_client and self.http_client is not None:
            await self.http_client.aclose()
            self.http_client = None
            self._owns_client = False

    def select_accept(self, required: PaymentRequired) -> PaymentAccept:
        preferred = self.preferred_network or self.adapter.network_id
        for accept in required.accepts:
            if self.adapter.matches_network(accept.network) or accept.network == preferred:
                return accept
        if required.accepts:
            # Fall back to first exact scheme entry
            for accept in required.accepts:
                if accept.scheme == "exact":
                    return accept
            return required.accepts[0]
        raise ValueError("PaymentRequired.accepts is empty")

    def build_payment_payload(
        self,
        required: PaymentRequired,
        accept: PaymentAccept | None = None,
        resource_url: str | None = None,
    ) -> PaymentPayload:
        accept = accept or self.select_accept(required)
        signed = self.adapter.sign_exact_payment(
            private_key=self.private_key,
            to_address=accept.pay_to,
            amount_atomic=accept.atomic_amount(),
        )
        auth = EIP3009Authorization.model_validate(signed.authorization)
        resource = required.resource
        if resource is None and resource_url:
            resource = ResourceInfo(url=resource_url)
        # Ensure accepted mirrors signed network/amount
        accept_copy = accept.model_copy(
            update={
                "network": signed.network,
                "amount": signed.value,
            }
        )
        return PaymentPayload(
            x402Version=2,
            resource=resource,
            accepted=accept_copy,
            payload=ExactEvmPayload(signature=signed.signature, authorization=auth),
        )

    async def fetch_with_payment(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        content: bytes | None = None,
        params: dict[str, Any] | None = None,
    ) -> X402ClientResult:
        """Full client cycle: request → 402 → sign → resubmit → resource."""
        client = await self._client()
        request_at = datetime.now(UTC)
        base_headers = dict(headers or {})

        logger.info("x402_client_request", method=method, url=url)
        first = await client.request(
            method,
            url,
            headers=base_headers,
            content=content,
            params=params,
        )

        # Free access or non-payment error
        if first.status_code != 402:
            return X402ClientResult(
                success=first.is_success,
                status_code=first.status_code,
                body=first.content,
                headers=dict(first.headers),
                request_at=request_at,
                confirmed_at=datetime.now(UTC),
                error=None if first.is_success else f"http_{first.status_code}",
            )

        pr_header = first.headers.get(HEADER_PAYMENT_REQUIRED) or first.headers.get(
            HEADER_PAYMENT_REQUIRED.lower()
        )
        # Some stacks also put requirements in the body
        payment_required: PaymentRequired | None = None
        if pr_header:
            payment_required = decode_payment_required(pr_header)
        else:
            try:
                payment_required = PaymentRequired.model_validate(first.json())
            except Exception as exc:
                return X402ClientResult(
                    success=False,
                    status_code=402,
                    body=first.content,
                    headers=dict(first.headers),
                    request_at=request_at,
                    error=f"missing_payment_required:{exc}",
                )

        try:
            payment_payload = self.build_payment_payload(
                payment_required, resource_url=url
            )
        except Exception as exc:
            logger.exception("x402_sign_failed")
            return X402ClientResult(
                success=False,
                status_code=402,
                body=first.content,
                headers=dict(first.headers),
                payment_required=payment_required,
                request_at=request_at,
                error=f"sign_failed:{exc}",
            )

        payment_at = datetime.now(UTC)
        sig_header = encode_payment_payload(payment_payload)
        phash = payload_hash(payment_payload)
        paid_headers = {**base_headers, HEADER_PAYMENT_SIGNATURE: sig_header}

        logger.info(
            "x402_client_resubmit",
            url=url,
            payload_hash=phash,
            network=payment_payload.accepted.network,
        )
        second = await client.request(
            method,
            url,
            headers=paid_headers,
            content=content,
            params=params,
        )
        confirmed_at = datetime.now(UTC)

        settlement: SettlementResponse | None = None
        resp_header = second.headers.get(HEADER_PAYMENT_RESPONSE) or second.headers.get(
            HEADER_PAYMENT_RESPONSE.lower()
        )
        if resp_header:
            try:
                settlement = decode_settlement_response(resp_header)
            except Exception as exc:
                logger.warning("x402_payment_response_decode_failed", error=str(exc))

        success = second.is_success and (settlement is None or settlement.success)
        return X402ClientResult(
            success=success,
            status_code=second.status_code,
            body=second.content,
            headers=dict(second.headers),
            payment_required=payment_required,
            payment_payload=payment_payload,
            settlement=settlement,
            payload_hash=phash,
            request_at=request_at,
            payment_at=payment_at,
            confirmed_at=confirmed_at,
            raw_payment_payload=payment_payload.model_dump_protocol(),
            error=None if success else (settlement.error_reason if settlement else f"http_{second.status_code}"),
        )
