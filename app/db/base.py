"""SQLAlchemy declarative base and mixins shared by all models."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, Enum, MetaData, Uuid, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.enums import EntityStatus

# datetime already imported for TimestampMixin.onupdate

# Consistent naming for Alembic autogenerate + Postgres constraints
convention = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=convention)


class TimestampMixin:
    """created_at / updated_at on every table."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        # Client-side onupdate avoids async MissingGreenlet on attribute access
        # after flush (server-side func.now() onupdate expires the column).
        onupdate=datetime.utcnow,
        nullable=False,
    )


class UUIDPrimaryKeyMixin:
    # as_uuid=False stores canonical string UUIDs (portable across Postgres + SQLite tests)
    id: Mapped[str] = mapped_column(
        Uuid(as_uuid=False),
        primary_key=True,
        default=lambda: str(uuid4()),
    )


class StatusMixin:
    """Reusable status enum: pending / completed / failed / flagged."""

    status: Mapped[EntityStatus] = mapped_column(
        Enum(
            EntityStatus,
            name="entity_status",
            values_callable=lambda enum_cls: [e.value for e in enum_cls],
            native_enum=True,
            create_constraint=False,
        ),
        nullable=False,
        default=EntityStatus.PENDING,
        server_default=EntityStatus.PENDING.value,
        index=True,
    )
