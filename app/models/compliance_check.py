"""ComplianceCheck: durable evaluation record for providers and transactions.

WHY THIS TABLE EXISTS (regulator / investor plain language)
----------------------------------------------------------
Every compliance decision must be reconstructable after the fact: who was
checked, what type of check ran, which external provider (or mock) responded,
what decision was made, and how the review state evolved. Nigerian AML and
CBN-aligned expectations require an audit trail that is independent of whether
settlement later succeeded. This table is that trail for individual checks;
AuditLog captures each state transition with actor and reason.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import ComplianceState
from app.db.base import Base, StatusMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.transaction import Transaction


class ComplianceCheck(Base, UUIDPrimaryKeyMixin, TimestampMixin, StatusMixin):
    __tablename__ = "compliance_checks"

    # Subject: at least one of transaction_id / provider_id / agent_id is set
    transaction_id: Mapped[str | None] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("transactions.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    provider_id: Mapped[str | None] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("providers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    agent_id: Mapped[str | None] = mapped_column(
        Uuid(as_uuid=False),
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # provider_onboarding | transaction_pattern | composite
    check_type: Mapped[str] = mapped_column(String(64), nullable=False, default="composite")

    # State machine: pending_review → cleared | flagged → manual_review → cleared | blocked
    compliance_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ComplianceState.PENDING_REVIEW.value,
        server_default=ComplianceState.PENDING_REVIEW.value,
        index=True,
    )

    # pass | fail | review | timeout | error — decision separate from lifecycle EntityStatus
    decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    policy_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # External provider code when real APIs are wired (e.g. mock_sanctions, complyadvantage)
    screening_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reasons: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_result: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Risk scoring for pattern checks / auto-block thresholds (0–100)
    risk_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Whether this check is allowed to block settlement authorization (onboarding: yes;
    # transaction_pattern: no by default — async flag only unless auto-block fires)
    blocks_settlement: Mapped[bool] = mapped_column(
        Boolean(),
        default=False,
        server_default="false",
        nullable=False,
    )

    # Human review trail
    reviewed_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    transaction: Mapped[Transaction | None] = relationship(
        "Transaction",
        back_populates="compliance_checks",
    )

    def __repr__(self) -> str:
        return (
            f"<ComplianceCheck id={self.id!s} type={self.check_type!r} "
            f"state={self.compliance_state!r} decision={self.decision!r}>"
        )
