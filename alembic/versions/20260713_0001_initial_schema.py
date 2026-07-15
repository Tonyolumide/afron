"""initial schema: agents, providers, transactions, compliance_checks, audit_logs

Revision ID: 20260713_0001
Revises:
Create Date: 2026-07-13

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260713_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Native PG enum: create once with checkfirst, never again via create_table.
entity_status = postgresql.ENUM(
    "pending",
    "completed",
    "failed",
    "flagged",
    name="entity_status",
    create_type=False,
)


def upgrade() -> None:
    # Create enum via raw SQL only. Avoid Enum.create()/create_table emitting
    # a second CREATE TYPE (asyncpg checkfirst is unreliable mid-migration).
    op.execute(
        sa.text(
            """
            DO $$ BEGIN
                CREATE TYPE entity_status AS ENUM
                    ('pending', 'completed', 'failed', 'flagged');
            EXCEPTION
                WHEN duplicate_object THEN null;
            END $$;
            """
        )
    )

    op.create_table(
        "agents",
        sa.Column("id", sa.UUID(as_uuid=False), primary_key=True, nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("principal_ref", sa.String(length=255), nullable=True),
        sa.Column("api_key_hash", sa.String(length=64), nullable=False),
        sa.Column("hmac_secret", sa.Text(), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "status",
            entity_status,
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agents")),
        sa.UniqueConstraint("api_key_hash", name=op.f("uq_agents_api_key_hash")),
    )
    op.create_index(op.f("ix_agents_principal_ref"), "agents", ["principal_ref"])
    op.create_index(op.f("ix_agents_api_key_hash"), "agents", ["api_key_hash"])
    op.create_index(op.f("ix_agents_status"), "agents", ["status"])

    op.create_table(
        "providers",
        sa.Column("id", sa.UUID(as_uuid=False), primary_key=True, nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("slug", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("settlement_config", sa.Text(), nullable=True),
        sa.Column(
            "status",
            entity_status,
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_providers")),
        sa.UniqueConstraint("slug", name=op.f("uq_providers_slug")),
    )
    op.create_index(op.f("ix_providers_slug"), "providers", ["slug"])
    op.create_index(op.f("ix_providers_status"), "providers", ["status"])

    op.create_table(
        "transactions",
        sa.Column("id", sa.UUID(as_uuid=False), primary_key=True, nullable=False),
        sa.Column("agent_id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("provider_id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("amount", sa.Numeric(precision=24, scale=12), nullable=False),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("network", sa.String(length=64), nullable=True),
        sa.Column("x402_payment_ref", sa.String(length=255), nullable=True),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.Column(
            "status",
            entity_status,
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["agents.id"],
            name=op.f("fk_transactions_agent_id_agents"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["provider_id"],
            ["providers.id"],
            name=op.f("fk_transactions_provider_id_providers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transactions")),
        sa.UniqueConstraint(
            "agent_id",
            "idempotency_key",
            name="uq_transactions_agent_idempotency",
        ),
    )
    op.create_index(op.f("ix_transactions_agent_id"), "transactions", ["agent_id"])
    op.create_index(op.f("ix_transactions_provider_id"), "transactions", ["provider_id"])
    op.create_index(
        op.f("ix_transactions_x402_payment_ref"),
        "transactions",
        ["x402_payment_ref"],
    )
    op.create_index(op.f("ix_transactions_status"), "transactions", ["status"])

    op.create_table(
        "compliance_checks",
        sa.Column("id", sa.UUID(as_uuid=False), primary_key=True, nullable=False),
        sa.Column("transaction_id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("check_type", sa.String(length=64), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=True),
        sa.Column("policy_version", sa.String(length=64), nullable=True),
        sa.Column("provider_ref", sa.String(length=255), nullable=True),
        sa.Column("reasons", sa.Text(), nullable=True),
        sa.Column("raw_result", sa.Text(), nullable=True),
        sa.Column(
            "status",
            entity_status,
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["transactions.id"],
            name=op.f("fk_compliance_checks_transaction_id_transactions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_compliance_checks")),
    )
    op.create_index(
        op.f("ix_compliance_checks_transaction_id"),
        "compliance_checks",
        ["transaction_id"],
    )
    op.create_index(op.f("ix_compliance_checks_status"), "compliance_checks", ["status"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.UUID(as_uuid=False), primary_key=True, nullable=False),
        sa.Column("event_type", sa.String(length=128), nullable=False),
        sa.Column("actor", sa.String(length=255), nullable=False),
        sa.Column("subject_type", sa.String(length=64), nullable=True),
        sa.Column("subject_id", sa.String(length=64), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("transaction_id", sa.String(length=64), nullable=True),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column(
            "status",
            entity_status,
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )
    op.create_index(op.f("ix_audit_logs_event_type"), "audit_logs", ["event_type"])
    op.create_index(op.f("ix_audit_logs_subject_type"), "audit_logs", ["subject_type"])
    op.create_index(op.f("ix_audit_logs_subject_id"), "audit_logs", ["subject_id"])
    op.create_index(op.f("ix_audit_logs_request_id"), "audit_logs", ["request_id"])
    op.create_index(op.f("ix_audit_logs_transaction_id"), "audit_logs", ["transaction_id"])
    op.create_index(op.f("ix_audit_logs_status"), "audit_logs", ["status"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("compliance_checks")
    op.drop_table("transactions")
    op.drop_table("providers")
    op.drop_table("agents")
    entity_status.drop(op.get_bind(), checkfirst=True)
