"""AuditLog: append-oriented compliance and operational events."""

from __future__ import annotations

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, StatusMixin, TimestampMixin, UUIDPrimaryKeyMixin


class AuditLog(Base, UUIDPrimaryKeyMixin, TimestampMixin, StatusMixin):
    """Append-only intent: application code should insert, not update payload.

    Status is retained for the shared mixin pattern; prefer status=completed
    for successfully recorded events.
    """

    __tablename__ = "audit_logs"

    event_type: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    # agent:{id} | system | operator:{id}
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    # Optional subject references for reconstruction
    subject_type: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    subject_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    transaction_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:
        return f"<AuditLog id={self.id!s} event_type={self.event_type!r}>"
