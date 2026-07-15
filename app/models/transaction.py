"""Transaction: payment intent / settlement unit of work."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, StatusMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.agent import Agent
    from app.models.compliance_check import ComplianceCheck
    from app.models.ngn_payout import NgnPayoutSource
    from app.models.provider import Provider


class Transaction(Base, UUIDPrimaryKeyMixin, TimestampMixin, StatusMixin):
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("agent_id", "idempotency_key", name="uq_transactions_agent_idempotency"),
    )

    agent_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("agents.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    provider_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("providers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # Client-supplied or payload-hash derived; unique per agent (ADR idempotency)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)

    amount: Mapped[Decimal] = mapped_column(Numeric(24, 12), nullable=False)
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="USDC")
    network: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # External payment proof / facilitator reference (nullable until paid)
    x402_payment_ref: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- x402 settlement fields ---
    # SHA-256 of canonical PaymentPayload JSON — global idempotency for retries
    payload_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True, unique=True, index=True
    )
    payment_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    onchain_tx_hash: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    # Timing for latency demos (request → sign → confirm)
    request_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payment_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    settlement_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # client = we pay; server = partner pays us
    direction: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)

    # NGN bridge lifecycle mirror (null until USDC settlement completes)
    # settled_usdc | ngn_payout_pending | ngn_payout_complete | ngn_payout_failed_retry
    bridge_state: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)

    agent: Mapped[Agent] = relationship("Agent", back_populates="transactions")
    provider: Mapped[Provider] = relationship("Provider", back_populates="transactions")
    compliance_checks: Mapped[list[ComplianceCheck]] = relationship(
        "ComplianceCheck",
        back_populates="transaction",
        lazy="selectin",
    )
    ngn_payout_sources: Mapped[list[NgnPayoutSource]] = relationship(
        "NgnPayoutSource",
        back_populates="transaction",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<Transaction id={self.id!s} status={self.status} amount={self.amount}>"
