"""NgnPayout: USDC → NGN off-ramp orchestration record + funding links.

Every NGN payout is traceable to the USDC Transaction row(s) that funded it
via NgnPayoutSource. Exchange rate and timestamps are first-class columns
for audit/reconciliation (not buried only in JSON).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import NgnPayoutState
from app.db.base import Base, StatusMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.provider import Provider
    from app.models.transaction import Transaction


class NgnPayout(Base, UUIDPrimaryKeyMixin, TimestampMixin, StatusMixin):
    __tablename__ = "ngn_payouts"

    provider_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("providers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # State machine: settled_usdc → ngn_payout_pending → complete | failed_retry
    payout_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=NgnPayoutState.SETTLED_USDC.value,
        server_default=NgnPayoutState.SETTLED_USDC.value,
        index=True,
    )

    # Economics
    usdc_amount: Mapped[Decimal] = mapped_column(Numeric(24, 12), nullable=False)
    # NGN amount filled when rate is applied / payout submitted
    ngn_amount: Mapped[Decimal | None] = mapped_column(Numeric(24, 2), nullable=True)
    # NGN per 1 USDC at conversion time
    exchange_rate: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    rate_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rate_source: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Off-ramp partner (mock until licensed partner wired)
    off_ramp_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    off_ramp_ref: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    # Opaque destination ref (never store full account secrets in logs)
    destination_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)

    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=5, server_default="5")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    initiated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Free-form partner payload (mock/real) — always may contain _mock flag
    raw_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    provider: Mapped[Provider] = relationship("Provider", back_populates="ngn_payouts")
    sources: Mapped[list[NgnPayoutSource]] = relationship(
        "NgnPayoutSource",
        back_populates="payout",
        lazy="selectin",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return (
            f"<NgnPayout id={self.id!s} state={self.payout_state!r} "
            f"usdc={self.usdc_amount} ngn={self.ngn_amount}>"
        )


class NgnPayoutSource(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Links a payout to the exact USDC Transaction(s) that funded it.

    WHY: Compliance and auditors must reconstruct: which on-chain settlement
    funded which Naira transfer, at what rate, without ambiguity.
    """

    __tablename__ = "ngn_payout_sources"
    __table_args__ = (
        UniqueConstraint(
            "payout_id",
            "transaction_id",
            name="uq_ngn_payout_sources_payout_tx",
        ),
    )

    payout_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("ngn_payouts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transaction_id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # Portion of the USDC tx allocated to this payout (usually full amount)
    usdc_amount: Mapped[Decimal] = mapped_column(Numeric(24, 12), nullable=False)
    onchain_tx_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)

    payout: Mapped[NgnPayout] = relationship("NgnPayout", back_populates="sources")
    transaction: Mapped[Transaction] = relationship(
        "Transaction",
        back_populates="ngn_payout_sources",
    )
