"""x402 V2 protocol types, headers, and codec helpers.

Spec references:
  - https://docs.x402.org/core-concepts/http-402
  - https://docs.x402.org/guides/migration-v1-to-v2
  - https://github.com/x402-foundation/x402/blob/main/specs/schemes/exact/scheme_exact_evm.md

Headers (V2):
  PAYMENT-REQUIRED   Server → Client  Base64(JSON PaymentRequired)
  PAYMENT-SIGNATURE  Client → Server  Base64(JSON PaymentPayload)
  PAYMENT-RESPONSE   Server → Client  Base64(JSON SettlementResponse)
"""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


# --- Spec header names (V2; not the legacy X-PAYMENT / X-PAYMENT-RESPONSE) ---
HEADER_PAYMENT_REQUIRED = "PAYMENT-REQUIRED"
HEADER_PAYMENT_SIGNATURE = "PAYMENT-SIGNATURE"
HEADER_PAYMENT_RESPONSE = "PAYMENT-RESPONSE"

X402_VERSION = 2


class SettlementDirection(StrEnum):
    """Whether we are the buyer (client) or seller (server/facilitator)."""

    CLIENT = "client"  # we pay an external x402 resource
    SERVER = "server"  # partner pays us for a gated resource


class ResourceInfo(BaseModel):
    model_config = ConfigDict(extra="allow")

    url: str
    description: str = ""
    mime_type: str = Field(default="application/json", alias="mimeType")

    def model_dump_protocol(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "description": self.description,
            "mimeType": self.mime_type,
        }


class PaymentAccept(BaseModel):
    """One entry in PaymentRequired.accepts (exact scheme on EVM)."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    scheme: str = "exact"
    network: str  # CAIP-2, e.g. eip155:8453 (Base) or eip155:84532 (Base Sepolia)
    # V2 field name is `amount`; V1 used `maxAmountRequired` — we accept both on decode.
    amount: str | None = None
    max_amount_required: str | None = Field(default=None, alias="maxAmountRequired")
    asset: str
    pay_to: str = Field(alias="payTo")
    max_timeout_seconds: int = Field(default=60, alias="maxTimeoutSeconds")
    resource: str | None = None
    description: str | None = None
    mime_type: str | None = Field(default=None, alias="mimeType")
    extra: dict[str, Any] = Field(default_factory=dict)

    def atomic_amount(self) -> str:
        """Return amount in atomic units (USDC 6 decimals as integer string)."""
        value = self.amount if self.amount is not None else self.max_amount_required
        if value is None:
            raise ValueError("PaymentAccept requires amount or maxAmountRequired")
        return str(value)

    def model_dump_protocol(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "scheme": self.scheme,
            "network": self.network,
            "amount": self.atomic_amount(),
            "maxAmountRequired": self.atomic_amount(),  # dual for V1 clients
            "asset": self.asset,
            "payTo": self.pay_to,
            "maxTimeoutSeconds": self.max_timeout_seconds,
            "extra": self.extra or {
                "name": "USDC",
                "version": "2",
                "assetTransferMethod": "eip3009",
            },
        }
        if self.resource:
            data["resource"] = self.resource
        if self.description:
            data["description"] = self.description
        if self.mime_type:
            data["mimeType"] = self.mime_type
        return data


class PaymentRequired(BaseModel):
    """Body + PAYMENT-REQUIRED header payload for HTTP 402."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    x402_version: int = Field(default=X402_VERSION, alias="x402Version")
    accepts: list[PaymentAccept]
    resource: ResourceInfo | None = None
    error: str | None = "PAYMENT-SIGNATURE header is required"

    def model_dump_protocol(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "x402Version": self.x402_version,
            "accepts": [a.model_dump_protocol() for a in self.accepts],
            "error": self.error,
        }
        if self.resource:
            out["resource"] = self.resource.model_dump_protocol()
        return out


class EIP3009Authorization(BaseModel):
    model_config = ConfigDict(extra="allow")

    from_address: str = Field(alias="from")
    to: str
    value: str
    valid_after: str = Field(alias="validAfter")
    valid_before: str = Field(alias="validBefore")
    nonce: str

    def model_dump_protocol(self) -> dict[str, Any]:
        return {
            "from": self.from_address,
            "to": self.to,
            "value": self.value,
            "validAfter": self.valid_after,
            "validBefore": self.valid_before,
            "nonce": self.nonce,
        }


class ExactEvmPayload(BaseModel):
    """payload field for exact + eip3009."""

    model_config = ConfigDict(extra="allow")

    signature: str
    authorization: EIP3009Authorization

    def model_dump_protocol(self) -> dict[str, Any]:
        return {
            "signature": self.signature,
            "authorization": self.authorization.model_dump_protocol(),
        }


class PaymentPayload(BaseModel):
    """PAYMENT-SIGNATURE header contents (V2)."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    x402_version: int = Field(default=X402_VERSION, alias="x402Version")
    resource: ResourceInfo | None = None
    accepted: PaymentAccept
    payload: ExactEvmPayload

    def model_dump_protocol(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "x402Version": self.x402_version,
            "accepted": self.accepted.model_dump_protocol(),
            "payload": self.payload.model_dump_protocol(),
        }
        if self.resource:
            out["resource"] = self.resource.model_dump_protocol()
        return out


class SettlementResponse(BaseModel):
    """PAYMENT-RESPONSE header contents after verify/settle."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    success: bool
    transaction: str | None = None  # on-chain tx hash when settled
    network: str | None = None
    payer: str | None = None
    error_reason: str | None = Field(default=None, alias="errorReason")

    def model_dump_protocol(self) -> dict[str, Any]:
        data: dict[str, Any] = {"success": self.success}
        if self.transaction is not None:
            data["transaction"] = self.transaction
        if self.network is not None:
            data["network"] = self.network
        if self.payer is not None:
            data["payer"] = self.payer
        if self.error_reason is not None:
            data["errorReason"] = self.error_reason
        return data


class VerifyRequest(BaseModel):
    """POST /verify body (facilitator)."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    x402_version: int = Field(default=X402_VERSION, alias="x402Version")
    payment_payload: dict[str, Any] = Field(alias="paymentPayload")
    payment_requirements: dict[str, Any] = Field(alias="paymentRequirements")


class VerifyResponse(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    is_valid: bool = Field(alias="isValid")
    invalid_reason: str | None = Field(default=None, alias="invalidReason")
    payer: str | None = None


class SettleRequest(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    x402_version: int = Field(default=X402_VERSION, alias="x402Version")
    payment_payload: dict[str, Any] = Field(alias="paymentPayload")
    payment_requirements: dict[str, Any] = Field(alias="paymentRequirements")


# --- Codec helpers ---


def b64_encode_json(data: dict[str, Any]) -> str:
    raw = json.dumps(data, separators=(",", ":"), sort_keys=False).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def b64_decode_json(header_value: str) -> dict[str, Any]:
    raw = base64.b64decode(header_value.encode("ascii"))
    return json.loads(raw.decode("utf-8"))


def encode_payment_required(req: PaymentRequired) -> str:
    return b64_encode_json(req.model_dump_protocol())


def decode_payment_required(header_value: str) -> PaymentRequired:
    data = b64_decode_json(header_value)
    return PaymentRequired.model_validate(data)


def encode_payment_payload(payload: PaymentPayload) -> str:
    return b64_encode_json(payload.model_dump_protocol())


def decode_payment_payload(header_value: str) -> PaymentPayload:
    data = b64_decode_json(header_value)
    return PaymentPayload.model_validate(data)


def encode_settlement_response(resp: SettlementResponse) -> str:
    return b64_encode_json(resp.model_dump_protocol())


def decode_settlement_response(header_value: str) -> SettlementResponse:
    data = b64_decode_json(header_value)
    return SettlementResponse.model_validate(data)


def payload_hash(payload: PaymentPayload | dict[str, Any]) -> str:
    """Stable SHA-256 over canonical payment payload JSON — idempotency key."""
    if isinstance(payload, PaymentPayload):
        data = payload.model_dump_protocol()
    else:
        data = payload
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def iso_now() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
