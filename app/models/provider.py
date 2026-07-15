"""Provider: service/data provider made agent-payable."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from decimal import Decimal

from sqlalchemy import Boolean, DateTime, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import ComplianceState, ProviderCategory, SettlementPreference
from app.db.base import Base, StatusMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.ngn_payout import NgnPayout
    from app.models.transaction import Transaction


class Provider(Base, UUIDPrimaryKeyMixin, TimestampMixin, StatusMixin):
    __tablename__ = "providers"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Settlement destination / config JSON stored as text for Batch scaffold
    settlement_config: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Compliance / onboarding (no real BVN/NIN data stored until legal review) ---
    # Legal / trade name of the business entity being screened
    legal_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Jurisdiction of registration (e.g. NG)
    jurisdiction: Mapped[str | None] = mapped_column(String(8), nullable=True, default="NG")
    # Opaque business registration reference (CAC number placeholder) — not BVN/NIN
    business_registration_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Mirror of latest onboarding compliance state machine value
    compliance_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ComplianceState.PENDING_REVIEW.value,
        server_default=ComplianceState.PENDING_REVIEW.value,
        index=True,
    )
    compliance_cleared_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # --- NGN bridge preference (post-x402, optional) ---
    # hold_usdc | auto_convert_ngn
    settlement_preference: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=SettlementPreference.HOLD_USDC.value,
        server_default=SettlementPreference.HOLD_USDC.value,
        index=True,
    )
    # Opaque bank/wallet destination reference for licensed off-ramp partner
    # (not full account PAN — partner vault refs only)
    ngn_destination_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ngn_account_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # --- Directory / Agent.market profile ---
    category: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=ProviderCategory.OTHER.value,
        server_default=ProviderCategory.OTHER.value,
        index=True,
    )
    # Per-call list price in USDC (agent-readable pricing)
    price_usdc_per_call: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 12),
        nullable=True,
    )
    # Public resource path / URL agents call (x402-payable)
    resource_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # Whether this provider appears in the public directory
    is_listed: Mapped[bool] = mapped_column(
        Boolean(),
        nullable=False,
        default=False,
        server_default="false",
        index=True,
    )
    # Human-facing short blurb (Batch 6 UI will render this)
    listing_summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Reputation (computed on schedule from Transaction history — not self-reported) ---
    reputation_score: Mapped[int] = mapped_column(
        Integer(),
        nullable=False,
        default=0,
        server_default="0",
        index=True,
    )
    success_rate: Mapped[Decimal | None] = mapped_column(Numeric(8, 6), nullable=True)
    avg_response_ms: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    total_transactions: Mapped[int] = mapped_column(
        Integer(), nullable=False, default=0, server_default="0"
    )
    completed_transactions: Mapped[int] = mapped_column(
        Integer(), nullable=False, default=0, server_default="0"
    )
    failed_transactions: Mapped[int] = mapped_column(
        Integer(), nullable=False, default=0, server_default="0"
    )
    # Count of compliance checks that ended flagged/blocked for this provider
    compliance_flag_count: Mapped[int] = mapped_column(
        Integer(), nullable=False, default=0, server_default="0"
    )
    reputation_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    transactions: Mapped[list[Transaction]] = relationship(
        "Transaction",
        back_populates="provider",
        lazy="selectin",
    )
    ngn_payouts: Mapped[list[NgnPayout]] = relationship(
        "NgnPayout",
        back_populates="provider",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<Provider id={self.id!s} slug={self.slug!r} status={self.status}>"
