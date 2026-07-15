"""BridgeService — after USDC settles, optionally convert to NGN.

Orchestration only: preference routing, state machine, retries, audit trail.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings, get_settings
from app.core.enums import EntityStatus, NgnPayoutState, SettlementPreference
from app.core.logging import get_logger, get_request_id
from app.models.audit_log import AuditLog
from app.models.ngn_payout import NgnPayout, NgnPayoutSource
from app.models.provider import Provider
from app.models.transaction import Transaction
from app.services.bridge.offramp.interface import OffRampProvider, OffRampStatus
from app.services.bridge.offramp.mock import MockOffRampProvider
from app.services.bridge.state_machine import (
    InvalidNgnPayoutTransition,
    NgnPayoutStateMachine,
)

logger = get_logger(__name__)


class BridgeService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings | None = None,
        *,
        off_ramp: OffRampProvider | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.off_ramp = off_ramp or MockOffRampProvider(
            mode=self.settings.bridge_mock_offramp_mode,
            rate_ngn_per_usdc=Decimal(str(self.settings.bridge_mock_fx_rate)),
        )

    async def _audit(
        self,
        *,
        event_type: str,
        actor: str,
        subject_type: str,
        subject_id: str | None,
        transaction_id: str | None,
        payload: dict[str, Any],
        status: EntityStatus = EntityStatus.COMPLETED,
    ) -> AuditLog:
        entry = AuditLog(
            event_type=event_type,
            actor=actor,
            subject_type=subject_type,
            subject_id=subject_id,
            request_id=get_request_id(),
            transaction_id=transaction_id,
            payload=json.dumps(payload, default=str),
            status=status,
        )
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def _transition(
        self,
        payout: NgnPayout,
        target: NgnPayoutState,
        *,
        actor: str,
        reason: str,
        extra: dict[str, Any] | None = None,
    ) -> NgnPayout:
        from_state = payout.payout_state
        to_state = NgnPayoutStateMachine.transition(
            from_state, target, reason=reason, actor=actor
        )
        payout.payout_state = to_state.value
        if to_state == NgnPayoutState.NGN_PAYOUT_COMPLETE:
            payout.status = EntityStatus.COMPLETED
            payout.completed_at = datetime.now(UTC)
            payout.last_error = None
        elif to_state == NgnPayoutState.NGN_PAYOUT_FAILED_RETRY:
            payout.status = EntityStatus.FAILED
        elif to_state == NgnPayoutState.NGN_PAYOUT_PENDING:
            payout.status = EntityStatus.PENDING
            if payout.initiated_at is None:
                payout.initiated_at = datetime.now(UTC)
        else:
            payout.status = EntityStatus.PENDING

        # Mirror on source transactions
        for src in payout.sources:
            tx = (
                await self.session.execute(
                    select(Transaction).where(Transaction.id == src.transaction_id)
                )
            ).scalar_one_or_none()
            if tx is not None:
                tx.bridge_state = to_state.value

        await self.session.flush()
        await self._audit(
            event_type="bridge.payout.state_transition",
            actor=actor,
            subject_type="ngn_payout",
            subject_id=str(payout.id),
            transaction_id=payout.sources[0].transaction_id if payout.sources else None,
            payload={
                "payout_id": str(payout.id),
                "from_state": from_state,
                "to_state": to_state.value,
                "reason": reason,
                "retry_count": payout.retry_count,
                "usdc_amount": str(payout.usdc_amount),
                "ngn_amount": str(payout.ngn_amount) if payout.ngn_amount is not None else None,
                "exchange_rate": str(payout.exchange_rate)
                if payout.exchange_rate is not None
                else None,
                "extra": extra or {},
            },
            status=payout.status,
        )
        logger.info(
            "bridge_payout_transition",
            payout_id=str(payout.id),
            from_state=from_state,
            to_state=to_state.value,
            actor=actor,
            reason=reason,
        )
        return payout

    async def on_usdc_settled(
        self,
        transaction: Transaction,
        *,
        actor: str = "system",
        auto_submit: bool | None = None,
    ) -> NgnPayout | None:
        """Entry point AFTER x402 USDC settlement confirms.

        Creates a payout shell in settled_usdc, links funding sources, then:
          - hold_usdc → leave at settled_usdc (terminal preference)
          - auto_convert_ngn → submit off-ramp (pending → complete|failed_retry)
        """
        if transaction.status != EntityStatus.COMPLETED:
            logger.warning(
                "bridge_skip_non_completed_tx",
                transaction_id=str(transaction.id),
                status=str(transaction.status),
            )
            return None

        # Idempotent: existing source for this transaction?
        existing = (
            await self.session.execute(
                select(NgnPayoutSource)
                .where(NgnPayoutSource.transaction_id == str(transaction.id))
                .options(selectinload(NgnPayoutSource.payout))
            )
        ).scalar_one_or_none()
        if existing is not None:
            logger.info(
                "bridge_idempotent_hit",
                transaction_id=str(transaction.id),
                payout_id=str(existing.payout_id),
            )
            return existing.payout

        provider = (
            await self.session.execute(
                select(Provider).where(Provider.id == transaction.provider_id)
            )
        ).scalar_one_or_none()
        if provider is None:
            raise ValueError(f"Provider not found for transaction {transaction.id}")

        usdc = Decimal(transaction.amount)
        payout = NgnPayout(
            provider_id=str(provider.id),
            payout_state=NgnPayoutState.SETTLED_USDC.value,
            usdc_amount=usdc,
            destination_ref=provider.ngn_destination_ref,
            max_retries=self.settings.bridge_max_retries,
            status=EntityStatus.PENDING,
            notes="Created after USDC settlement confirmation",
        )
        self.session.add(payout)
        await self.session.flush()

        source = NgnPayoutSource(
            payout_id=str(payout.id),
            transaction_id=str(transaction.id),
            usdc_amount=usdc,
            onchain_tx_hash=transaction.onchain_tx_hash,
        )
        self.session.add(source)
        transaction.bridge_state = NgnPayoutState.SETTLED_USDC.value
        await self.session.flush()
        # ensure relationship loaded
        await self.session.refresh(payout, attribute_names=["sources"])

        await self._audit(
            event_type="bridge.usdc_settled",
            actor=actor,
            subject_type="ngn_payout",
            subject_id=str(payout.id),
            transaction_id=str(transaction.id),
            payload={
                "payout_id": str(payout.id),
                "transaction_id": str(transaction.id),
                "onchain_tx_hash": transaction.onchain_tx_hash,
                "usdc_amount": str(usdc),
                "provider_id": str(provider.id),
                "settlement_preference": provider.settlement_preference,
                "why": (
                    "USDC settlement is source of truth; NGN is optional follow-on. "
                    "Funds cannot be lost: USDC remains linked even if NGN fails."
                ),
            },
        )

        pref = provider.settlement_preference or SettlementPreference.HOLD_USDC.value
        if pref == SettlementPreference.HOLD_USDC.value:
            await self._audit(
                event_type="bridge.hold_usdc",
                actor=actor,
                subject_type="ngn_payout",
                subject_id=str(payout.id),
                transaction_id=str(transaction.id),
                payload={
                    "payout_id": str(payout.id),
                    "preference": pref,
                    "message": "Provider elected hold_usdc; no off-ramp initiated",
                },
            )
            logger.info("bridge_hold_usdc", payout_id=str(payout.id))
            return payout

        if pref == SettlementPreference.AUTO_CONVERT_NGN.value:
            do_submit = (
                auto_submit
                if auto_submit is not None
                else self.settings.bridge_auto_submit
            )
            if do_submit:
                return await self.submit_ngn_payout(payout, actor=actor)
            return payout

        logger.warning("bridge_unknown_preference", preference=pref)
        return payout

    async def submit_ngn_payout(
        self,
        payout: NgnPayout,
        *,
        actor: str = "system",
    ) -> NgnPayout:
        """Move settled_usdc | failed_retry → pending, call off-ramp, then complete/fail."""
        # Reload sources if needed
        if not payout.sources:
            result = await self.session.execute(
                select(NgnPayout)
                .where(NgnPayout.id == payout.id)
                .options(selectinload(NgnPayout.sources))
            )
            payout = result.scalar_one()

        state = NgnPayoutStateMachine.parse(payout.payout_state)
        if state == NgnPayoutState.NGN_PAYOUT_COMPLETE:
            return payout

        if state == NgnPayoutState.NGN_PAYOUT_FAILED_RETRY:
            if payout.retry_count >= payout.max_retries:
                await self._audit(
                    event_type="bridge.payout.retries_exhausted",
                    actor=actor,
                    subject_type="ngn_payout",
                    subject_id=str(payout.id),
                    transaction_id=payout.sources[0].transaction_id if payout.sources else None,
                    payload={
                        "payout_id": str(payout.id),
                        "retry_count": payout.retry_count,
                        "max_retries": payout.max_retries,
                        "last_error": payout.last_error,
                        "message": (
                            "USDC remains settled and linked; ops must intervene. "
                            "No funds are in an unknown ledger."
                        ),
                    },
                    status=EntityStatus.FAILED,
                )
                return payout
            await self._transition(
                payout,
                NgnPayoutState.NGN_PAYOUT_PENDING,
                actor=actor,
                reason=f"retry_attempt_{payout.retry_count + 1}",
            )
        elif state == NgnPayoutState.SETTLED_USDC:
            await self._transition(
                payout,
                NgnPayoutState.NGN_PAYOUT_PENDING,
                actor=actor,
                reason="auto_convert_ngn_submit",
            )
        elif state != NgnPayoutState.NGN_PAYOUT_PENDING:
            raise InvalidNgnPayoutTransition(
                f"Cannot submit from state {payout.payout_state}"
            )

        provider = (
            await self.session.execute(
                select(Provider).where(Provider.id == payout.provider_id)
            )
        ).scalar_one()
        dest = payout.destination_ref or provider.ngn_destination_ref
        if not dest:
            payout.last_error = "missing_ngn_destination_ref"
            payout.retry_count += 1
            delay = self._retry_delay(payout.retry_count)
            payout.next_retry_at = datetime.now(UTC) + delay
            await self._transition(
                payout,
                NgnPayoutState.NGN_PAYOUT_FAILED_RETRY,
                actor=actor,
                reason="missing_destination",
                extra={"error": payout.last_error},
            )
            return payout

        idem_key = f"ngn-payout-{payout.id}-{payout.retry_count}"
        source_tx_ids = [s.transaction_id for s in payout.sources]

        try:
            result = await self.off_ramp.submit_payout(
                usdc_amount=payout.usdc_amount,
                destination_ref=dest,
                account_name=provider.ngn_account_name,
                idempotency_key=idem_key,
                metadata={
                    "payout_id": str(payout.id),
                    "source_transaction_ids": source_tx_ids,
                    "onchain_hashes": [s.onchain_tx_hash for s in payout.sources],
                },
            )
        except Exception as exc:
            logger.exception("bridge_offramp_exception", payout_id=str(payout.id))
            payout.last_error = f"offramp_exception:{exc}"
            payout.retry_count += 1
            payout.next_retry_at = datetime.now(UTC) + self._retry_delay(payout.retry_count)
            payout.raw_result = json.dumps({"error": str(exc)}, default=str)
            await self._transition(
                payout,
                NgnPayoutState.NGN_PAYOUT_FAILED_RETRY,
                actor=actor,
                reason="offramp_exception",
                extra={"error": str(exc)},
            )
            return payout

        payout.off_ramp_provider = result.provider_code
        payout.off_ramp_ref = result.reference_id
        payout.raw_result = json.dumps(result.raw, default=str)

        if result.quote is not None:
            payout.exchange_rate = result.quote.rate
            payout.ngn_amount = result.quote.ngn_amount
            payout.rate_timestamp = result.quote.rate_timestamp
            payout.rate_source = result.quote.source

        if result.status in {OffRampStatus.COMPLETED, OffRampStatus.ACCEPTED}:
            # Treat ACCEPTED as complete for mock instant rails; real partners
            # may leave ACCEPTED as pending until poll confirms.
            if result.status == OffRampStatus.ACCEPTED and self.settings.bridge_require_final_status:
                # Stay pending — ops/worker will poll
                await self._audit(
                    event_type="bridge.payout.accepted_pending_final",
                    actor=actor,
                    subject_type="ngn_payout",
                    subject_id=str(payout.id),
                    transaction_id=source_tx_ids[0] if source_tx_ids else None,
                    payload={
                        "off_ramp_ref": result.reference_id,
                        "status": result.status.value,
                    },
                )
                await self.session.flush()
                return payout

            await self._transition(
                payout,
                NgnPayoutState.NGN_PAYOUT_COMPLETE,
                actor=actor,
                reason=f"offramp_{result.status.value}",
                extra={
                    "off_ramp_ref": result.reference_id,
                    "exchange_rate": str(payout.exchange_rate),
                    "ngn_amount": str(payout.ngn_amount),
                    "is_mock": result.is_mock,
                },
            )
            return payout

        if result.status == OffRampStatus.DELAYED:
            # Delayed is not failure — stay pending with partner ref
            payout.last_error = None
            payout.notes = (payout.notes or "") + " | delayed_at_partner"
            await self._audit(
                event_type="bridge.payout.delayed",
                actor=actor,
                subject_type="ngn_payout",
                subject_id=str(payout.id),
                transaction_id=source_tx_ids[0] if source_tx_ids else None,
                payload={
                    "off_ramp_ref": result.reference_id,
                    "message": "Off-ramp delayed; USDC still linked; will poll/retry",
                },
            )
            await self.session.flush()
            return payout

        # FAILED
        payout.last_error = result.error or "offramp_failed"
        payout.retry_count += 1
        payout.next_retry_at = datetime.now(UTC) + self._retry_delay(payout.retry_count)
        await self._transition(
            payout,
            NgnPayoutState.NGN_PAYOUT_FAILED_RETRY,
            actor=actor,
            reason="offramp_failed",
            extra={"error": payout.last_error, "off_ramp_ref": result.reference_id},
        )
        return payout

    def _retry_delay(self, retry_count: int) -> timedelta:
        """Exponential backoff: base * 2^(retry-1), capped."""
        base = self.settings.bridge_retry_base_seconds
        cap = self.settings.bridge_retry_max_seconds
        seconds = min(cap, base * (2 ** max(0, retry_count - 1)))
        return timedelta(seconds=seconds)

    async def retry_payout(
        self,
        payout_id: str,
        *,
        actor: str,
    ) -> NgnPayout:
        payout = await self.get_payout(payout_id)
        if payout is None:
            raise ValueError(f"Payout not found: {payout_id}")
        if payout.payout_state != NgnPayoutState.NGN_PAYOUT_FAILED_RETRY.value:
            raise InvalidNgnPayoutTransition(
                f"Retry only from ngn_payout_failed_retry, got {payout.payout_state}"
            )
        return await self.submit_ngn_payout(payout, actor=actor)

    async def get_payout(self, payout_id: str) -> NgnPayout | None:
        result = await self.session.execute(
            select(NgnPayout)
            .where(NgnPayout.id == payout_id)
            .options(selectinload(NgnPayout.sources))
        )
        return result.scalar_one_or_none()

    async def list_payouts(
        self,
        *,
        states: list[str] | None = None,
        provider_id: str | None = None,
        limit: int = 100,
    ) -> list[NgnPayout]:
        q = select(NgnPayout).options(selectinload(NgnPayout.sources)).order_by(
            NgnPayout.created_at.desc()
        )
        if states:
            q = q.where(NgnPayout.payout_state.in_(states))
        if provider_id:
            q = q.where(NgnPayout.provider_id == provider_id)
        q = q.limit(limit)
        result = await self.session.execute(q)
        return list(result.scalars().all())

    async def process_due_retries(self, *, actor: str = "system") -> list[NgnPayout]:
        """Worker helper: retry failed payouts whose next_retry_at has passed."""
        now = datetime.now(UTC)
        result = await self.session.execute(
            select(NgnPayout)
            .where(NgnPayout.payout_state == NgnPayoutState.NGN_PAYOUT_FAILED_RETRY.value)
            .where(
                (NgnPayout.next_retry_at.is_(None)) | (NgnPayout.next_retry_at <= now)
            )
            .options(selectinload(NgnPayout.sources))
            .limit(50)
        )
        out: list[NgnPayout] = []
        for payout in result.scalars().all():
            if payout.retry_count >= payout.max_retries:
                continue
            out.append(await self.submit_ngn_payout(payout, actor=actor))
        return out
