"""Settlement orchestration: x402 flows + immutable Transaction/AuditLog records."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import EntityStatus
from app.core.logging import bind_transaction_id, get_logger, get_request_id
from app.models.audit_log import AuditLog
from app.models.transaction import Transaction
from app.services.compliance.gate import SettlementDeniedError, SettlementGate
from app.services.settlement.client import X402Client, X402ClientResult
from app.services.settlement.facilitator import Facilitator
from app.services.settlement.protocol import (
    HEADER_PAYMENT_REQUIRED,
    HEADER_PAYMENT_RESPONSE,
    HEADER_PAYMENT_SIGNATURE,
    PaymentAccept,
    PaymentPayload,
    PaymentRequired,
    ResourceInfo,
    SettlementDirection,
    SettlementResponse,
    VerifyResponse,
    decode_payment_payload,
    encode_payment_required,
    encode_settlement_response,
    payload_hash,
)

logger = get_logger(__name__)


def _usdc_atomic_to_decimal(atomic: str, decimals: int = 6) -> Decimal:
    return Decimal(atomic) / (Decimal(10) ** decimals)


def _serialize_timing(
    request_at: datetime | None,
    payment_at: datetime | None,
    confirmed_at: datetime | None,
) -> dict[str, Any]:
    def _iso(dt: datetime | None) -> str | None:
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.isoformat()

    out: dict[str, Any] = {
        "request_at": _iso(request_at),
        "payment_at": _iso(payment_at),
        "confirmed_at": _iso(confirmed_at),
    }
    if request_at and confirmed_at:
        out["total_latency_ms"] = int((confirmed_at - request_at).total_seconds() * 1000)
    if request_at and payment_at:
        out["sign_latency_ms"] = int((payment_at - request_at).total_seconds() * 1000)
    if payment_at and confirmed_at:
        out["settle_latency_ms"] = int((confirmed_at - payment_at).total_seconds() * 1000)
    return out


class SettlementService:
    """Coordinates client/server x402 settlement and durable audit records."""

    def __init__(
        self,
        session: AsyncSession,
        facilitator: Facilitator,
        *,
        default_network: str = "eip155:84532",
        default_asset: str = "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        pay_to: str = "0x0000000000000000000000000000000000000001",
    ) -> None:
        self.session = session
        self.facilitator = facilitator
        self.default_network = default_network
        self.default_asset = default_asset
        self.pay_to = pay_to

    async def _write_audit(
        self,
        *,
        event_type: str,
        actor: str,
        transaction_id: str | None,
        payload: dict[str, Any],
        status: EntityStatus = EntityStatus.COMPLETED,
        subject_type: str = "transaction",
        subject_id: str | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            event_type=event_type,
            actor=actor,
            subject_type=subject_type,
            subject_id=subject_id or transaction_id,
            request_id=get_request_id(),
            transaction_id=transaction_id,
            payload=json.dumps(payload, default=str),
            status=status,
        )
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def find_by_payload_hash(self, phash: str) -> Transaction | None:
        result = await self.session.execute(
            select(Transaction).where(Transaction.payload_hash == phash)
        )
        return result.scalar_one_or_none()

    async def record_client_settlement(
        self,
        *,
        agent_id: str,
        provider_id: str,
        result: X402ClientResult,
        resource_url: str,
    ) -> Transaction:
        """Persist outcome of a client (we pay) settlement attempt — success or fail."""
        phash = result.payload_hash
        if phash:
            existing = await self.find_by_payload_hash(phash)
            if existing is not None:
                logger.info(
                    "settlement_idempotent_hit",
                    transaction_id=str(existing.id),
                    payload_hash=phash,
                )
                await self._write_audit(
                    event_type="settlement.idempotent_replay",
                    actor=f"agent:{agent_id}",
                    transaction_id=str(existing.id),
                    payload={"payload_hash": phash, "original_status": existing.status.value},
                )
                return existing

        request_at = result.request_at or datetime.now(UTC)
        payment_at = result.payment_at
        confirmed_at = result.confirmed_at or datetime.now(UTC)
        timing = _serialize_timing(request_at, payment_at, confirmed_at)

        amount_atomic = "0"
        network = self.default_network
        if result.payment_payload is not None:
            amount_atomic = result.payment_payload.accepted.atomic_amount()
            network = result.payment_payload.accepted.network
        elif result.payment_required and result.payment_required.accepts:
            amount_atomic = result.payment_required.accepts[0].atomic_amount()
            network = result.payment_required.accepts[0].network

        status = EntityStatus.COMPLETED if result.success else EntityStatus.FAILED
        onchain = result.settlement.transaction if result.settlement else None
        idem_key = phash or f"client-{uuid4()}"

        meta = {
            "direction": SettlementDirection.CLIENT.value,
            "resource_url": resource_url,
            "timing": timing,
            "payment_payload": result.raw_payment_payload,
            "settlement": result.settlement.model_dump_protocol() if result.settlement else None,
            "error": result.error,
            "http_status": result.status_code,
        }

        tx = Transaction(
            agent_id=agent_id,
            provider_id=provider_id,
            idempotency_key=idem_key[:255],
            amount=_usdc_atomic_to_decimal(amount_atomic),
            currency="USDC",
            network=network,
            x402_payment_ref=onchain,
            payload_hash=phash,
            payment_payload_json=json.dumps(result.raw_payment_payload, default=str)
            if result.raw_payment_payload
            else None,
            onchain_tx_hash=onchain,
            request_at=request_at,
            payment_at=payment_at,
            confirmed_at=confirmed_at,
            settlement_error=result.error,
            direction=SettlementDirection.CLIENT.value,
            metadata_json=json.dumps(meta, default=str),
            status=status,
        )
        self.session.add(tx)
        await self.session.flush()
        bind_transaction_id(str(tx.id))

        await self._write_audit(
            event_type="settlement.client.completed"
            if result.success
            else "settlement.client.failed",
            actor=f"agent:{agent_id}",
            transaction_id=str(tx.id),
            payload=meta,
            status=status,
        )
        logger.info(
            "settlement_client_recorded",
            transaction_id=str(tx.id),
            status=status.value,
            payload_hash=phash,
            onchain_tx_hash=onchain,
            **{k: v for k, v in timing.items() if v is not None},
        )
        if result.success:
            await self._maybe_bridge_after_usdc(tx, actor=f"agent:{agent_id}")
        return tx

    async def _maybe_bridge_after_usdc(
        self,
        tx: Transaction,
        *,
        actor: str,
    ) -> None:
        """Optional NGN bridge AFTER USDC settlement confirms (never before)."""
        try:
            from app.services.bridge.service import BridgeService

            bridge = BridgeService(self.session)
            await bridge.on_usdc_settled(tx, actor=actor)
        except Exception as exc:
            # Bridge failures must not erase USDC settlement truth
            logger.exception(
                "bridge_after_usdc_failed",
                transaction_id=str(tx.id),
                error=str(exc),
            )
            await self._write_audit(
                event_type="bridge.after_usdc.error",
                actor=actor,
                transaction_id=str(tx.id),
                payload={
                    "transaction_id": str(tx.id),
                    "error": str(exc),
                    "message": "USDC remains settled; NGN bridge error is non-destructive",
                },
                status=EntityStatus.FAILED,
            )

    async def pay_resource(
        self,
        *,
        client: X402Client,
        agent_id: str,
        provider_id: str,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        content: bytes | None = None,
        enforce_compliance_gate: bool = True,
    ) -> tuple[X402ClientResult, Transaction]:
        """Client-side full cycle + durable record.

        Compliance runs BEFORE payment is attempted when enforce_compliance_gate
        is True (default). Pattern checks remain async elsewhere.
        """
        if enforce_compliance_gate:
            gate = SettlementGate(self.session)
            auth = await gate.authorize(provider_id=provider_id, agent_id=agent_id)
            if not auth.allowed:
                raise SettlementDeniedError(
                    f"Settlement denied by compliance gate: {'; '.join(auth.reasons)}"
                )

        result = await client.fetch_with_payment(
            method, url, headers=headers, content=content
        )
        # Idempotent retry: if same payload already settled, return original
        if result.payload_hash:
            existing = await self.find_by_payload_hash(result.payload_hash)
            if existing is not None:
                await self._write_audit(
                    event_type="settlement.idempotent_replay",
                    actor=f"agent:{agent_id}",
                    transaction_id=str(existing.id),
                    payload={"payload_hash": result.payload_hash},
                )
                return result, existing

        tx = await self.record_client_settlement(
            agent_id=agent_id,
            provider_id=provider_id,
            result=result,
            resource_url=url,
        )
        return result, tx

    def build_payment_required(
        self,
        *,
        resource_url: str,
        amount_atomic: str,
        description: str = "",
        network: str | None = None,
        asset: str | None = None,
        pay_to: str | None = None,
        max_timeout_seconds: int = 60,
    ) -> PaymentRequired:
        accept = PaymentAccept(
            scheme="exact",
            network=network or self.default_network,
            amount=amount_atomic,
            maxAmountRequired=amount_atomic,
            asset=asset or self.default_asset,
            payTo=pay_to or self.pay_to,
            maxTimeoutSeconds=max_timeout_seconds,
            resource=resource_url,
            description=description,
            mimeType="application/json",
            extra={
                "name": "USDC",
                "version": "2",
                "assetTransferMethod": "eip3009",
            },
        )
        return PaymentRequired(
            x402Version=2,
            accepts=[accept],
            resource=ResourceInfo(
                url=resource_url,
                description=description,
                mimeType="application/json",
            ),
            error="PAYMENT-SIGNATURE header is required",
        )

    def payment_required_headers(self, required: PaymentRequired) -> dict[str, str]:
        return {HEADER_PAYMENT_REQUIRED: encode_payment_required(required)}

    async def handle_server_payment(
        self,
        *,
        payment_signature_header: str | None,
        requirements: PaymentRequired,
        agent_id: str,
        provider_id: str,
        resource_url: str,
        enforce_compliance_gate: bool = True,
    ) -> tuple[bool, SettlementResponse | None, Transaction | None, dict[str, str]]:
        """Server-side: verify PAYMENT-SIGNATURE, settle, record, return headers.

        Returns (granted, settlement, transaction, response_headers).
        If no signature, caller should return 402 with payment_required_headers.

        When a payment signature is present, compliance gate runs BEFORE settle.
        """
        request_at = datetime.now(UTC)

        if not payment_signature_header:
            await self._write_audit(
                event_type="settlement.server.challenge",
                actor="system",
                transaction_id=None,
                payload={
                    "resource_url": resource_url,
                    "requirements": requirements.model_dump_protocol(),
                },
                subject_type="resource",
                subject_id=resource_url,
            )
            return False, None, None, self.payment_required_headers(requirements)

        payment_at = datetime.now(UTC)
        try:
            payload = decode_payment_payload(payment_signature_header)
        except Exception as exc:
            confirmed_at = datetime.now(UTC)
            tx = await self._record_server_failure(
                agent_id=agent_id,
                provider_id=provider_id,
                resource_url=resource_url,
                error=f"invalid_payment_signature:{exc}",
                request_at=request_at,
                payment_at=payment_at,
                confirmed_at=confirmed_at,
                raw_payload=None,
                phash=None,
            )
            resp = SettlementResponse(
                success=False,
                network=self.default_network,
                error_reason="invalid_payment_signature",
            )
            return False, resp, tx, {HEADER_PAYMENT_RESPONSE: encode_settlement_response(resp)}

        phash = payload_hash(payload)
        existing = await self.find_by_payload_hash(phash)
        if existing is not None:
            logger.info("settlement_server_idempotent", transaction_id=str(existing.id))
            await self._write_audit(
                event_type="settlement.idempotent_replay",
                actor=f"agent:{agent_id}",
                transaction_id=str(existing.id),
                payload={"payload_hash": phash},
            )
            # Reconstruct settlement response from stored record
            success = existing.status == EntityStatus.COMPLETED
            resp = SettlementResponse(
                success=success,
                transaction=existing.onchain_tx_hash,
                network=existing.network,
                error_reason=existing.settlement_error,
            )
            return success, resp, existing, {
                HEADER_PAYMENT_RESPONSE: encode_settlement_response(resp)
            }

        # Prefer matching accept entry from requirements
        required_accept = requirements.accepts[0]
        for acc in requirements.accepts:
            if acc.network == payload.accepted.network:
                required_accept = acc
                break

        if enforce_compliance_gate:
            gate = SettlementGate(self.session)
            auth = await gate.authorize(provider_id=provider_id, agent_id=agent_id)
            if not auth.allowed:
                confirmed_at = datetime.now(UTC)
                reason = f"compliance_gate_denied:{';'.join(auth.reasons)}"
                tx = await self._record_server_failure(
                    agent_id=agent_id,
                    provider_id=provider_id,
                    resource_url=resource_url,
                    error=reason,
                    request_at=request_at,
                    payment_at=payment_at,
                    confirmed_at=confirmed_at,
                    raw_payload=payload.model_dump_protocol(),
                    phash=phash,
                )
                resp = SettlementResponse(
                    success=False,
                    network=required_accept.network,
                    error_reason=reason,
                )
                return False, resp, tx, {
                    HEADER_PAYMENT_RESPONSE: encode_settlement_response(resp)
                }

        verified: VerifyResponse = await self.facilitator.verify(payload, required_accept)
        if not verified.is_valid:
            confirmed_at = datetime.now(UTC)
            tx = await self._record_server_attempt(
                agent_id=agent_id,
                provider_id=provider_id,
                resource_url=resource_url,
                payload=payload,
                phash=phash,
                settlement=SettlementResponse(
                    success=False,
                    network=required_accept.network,
                    error_reason=verified.invalid_reason,
                ),
                request_at=request_at,
                payment_at=payment_at,
                confirmed_at=confirmed_at,
                success=False,
            )
            resp = SettlementResponse(
                success=False,
                network=required_accept.network,
                error_reason=verified.invalid_reason,
            )
            return False, resp, tx, {HEADER_PAYMENT_RESPONSE: encode_settlement_response(resp)}

        settlement = await self.facilitator.settle(payload, required_accept)
        confirmed_at = datetime.now(UTC)
        tx = await self._record_server_attempt(
            agent_id=agent_id,
            provider_id=provider_id,
            resource_url=resource_url,
            payload=payload,
            phash=phash,
            settlement=settlement,
            request_at=request_at,
            payment_at=payment_at,
            confirmed_at=confirmed_at,
            success=settlement.success,
        )
        headers = {HEADER_PAYMENT_RESPONSE: encode_settlement_response(settlement)}
        return settlement.success, settlement, tx, headers

    async def _record_server_failure(
        self,
        *,
        agent_id: str,
        provider_id: str,
        resource_url: str,
        error: str,
        request_at: datetime,
        payment_at: datetime,
        confirmed_at: datetime,
        raw_payload: dict[str, Any] | None,
        phash: str | None,
    ) -> Transaction:
        timing = _serialize_timing(request_at, payment_at, confirmed_at)
        idem = phash or f"server-fail-{uuid4()}"
        meta = {
            "direction": SettlementDirection.SERVER.value,
            "resource_url": resource_url,
            "timing": timing,
            "error": error,
        }
        tx = Transaction(
            agent_id=agent_id,
            provider_id=provider_id,
            idempotency_key=idem[:255],
            amount=Decimal("0"),
            currency="USDC",
            network=self.default_network,
            payload_hash=phash,
            payment_payload_json=json.dumps(raw_payload) if raw_payload else None,
            request_at=request_at,
            payment_at=payment_at,
            confirmed_at=confirmed_at,
            settlement_error=error,
            direction=SettlementDirection.SERVER.value,
            metadata_json=json.dumps(meta, default=str),
            status=EntityStatus.FAILED,
        )
        self.session.add(tx)
        await self.session.flush()
        await self._write_audit(
            event_type="settlement.server.failed",
            actor=f"agent:{agent_id}",
            transaction_id=str(tx.id),
            payload=meta,
            status=EntityStatus.FAILED,
        )
        return tx

    async def _record_server_attempt(
        self,
        *,
        agent_id: str,
        provider_id: str,
        resource_url: str,
        payload: PaymentPayload,
        phash: str,
        settlement: SettlementResponse,
        request_at: datetime,
        payment_at: datetime,
        confirmed_at: datetime,
        success: bool,
    ) -> Transaction:
        timing = _serialize_timing(request_at, payment_at, confirmed_at)
        amount_atomic = payload.accepted.atomic_amount()
        raw = payload.model_dump_protocol()
        status = EntityStatus.COMPLETED if success else EntityStatus.FAILED
        meta = {
            "direction": SettlementDirection.SERVER.value,
            "resource_url": resource_url,
            "timing": timing,
            "payment_payload": raw,
            "settlement": settlement.model_dump_protocol(),
            "error": settlement.error_reason,
        }
        tx = Transaction(
            agent_id=agent_id,
            provider_id=provider_id,
            idempotency_key=phash[:255],
            amount=_usdc_atomic_to_decimal(amount_atomic),
            currency="USDC",
            network=payload.accepted.network,
            x402_payment_ref=settlement.transaction,
            payload_hash=phash,
            payment_payload_json=json.dumps(raw, default=str),
            onchain_tx_hash=settlement.transaction,
            request_at=request_at,
            payment_at=payment_at,
            confirmed_at=confirmed_at,
            settlement_error=settlement.error_reason,
            direction=SettlementDirection.SERVER.value,
            metadata_json=json.dumps(meta, default=str),
            status=status,
        )
        self.session.add(tx)
        await self.session.flush()
        bind_transaction_id(str(tx.id))
        await self._write_audit(
            event_type="settlement.server.completed" if success else "settlement.server.failed",
            actor=f"agent:{agent_id}",
            transaction_id=str(tx.id),
            payload=meta,
            status=status,
        )
        logger.info(
            "settlement_server_recorded",
            transaction_id=str(tx.id),
            status=status.value,
            payload_hash=phash,
            onchain_tx_hash=settlement.transaction,
            **{k: v for k, v in timing.items() if v is not None},
        )
        if success:
            await self._maybe_bridge_after_usdc(tx, actor=f"agent:{agent_id}")
        return tx
