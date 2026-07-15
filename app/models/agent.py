"""Agent: registered AI agent client (machine principal for payments)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, StatusMixin, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.transaction import Transaction


class Agent(Base, UUIDPrimaryKeyMixin, TimestampMixin, StatusMixin):
    __tablename__ = "agents"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Optional external principal reference (org/user) — expanded in later batches
    principal_ref: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)

    # Auth material for API-key + HMAC machine auth
    api_key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    hmac_secret: Mapped[str] = mapped_column(Text, nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    transactions: Mapped[list[Transaction]] = relationship(
        "Transaction",
        back_populates="agent",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<Agent id={self.id!s} name={self.name!r} status={self.status}>"
