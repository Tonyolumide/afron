"""NGN settlement bridge: provider preference, payouts, funding links

Revision ID: 20260713_0004
Revises: 20260713_0003
Create Date: 2026-07-13

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260713_0004"
down_revision: Union[str, None] = "20260713_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Reuse existing PG type from 0001 — do not emit CREATE TYPE again.
entity_status = postgresql.ENUM(
    "pending",
    "completed",
    "failed",
    "flagged",
    name="entity_status",
    create_type=False,
)


def upgrade() -> None:
    op.add_column(
        "providers",
        sa.Column(
            "settlement_preference",
            sa.String(length=32),
            server_default="hold_usdc",
            nullable=False,
        ),
    )
    op.add_column(
        "providers",
        sa.Column("ngn_destination_ref", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "providers",
        sa.Column("ngn_account_name", sa.String(length=255), nullable=True),
    )
    op.create_index(
        op.f("ix_providers_settlement_preference"),
        "providers",
        ["settlement_preference"],
    )

    op.add_column(
        "transactions",
        sa.Column("bridge_state", sa.String(length=32), nullable=True),
    )
    op.create_index(op.f("ix_transactions_bridge_state"), "transactions", ["bridge_state"])

    op.create_table(
        "ngn_payouts",
        sa.Column("id", sa.UUID(as_uuid=False), primary_key=True, nullable=False),
        sa.Column("provider_id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column(
            "payout_state",
            sa.String(length=32),
            server_default="settled_usdc",
            nullable=False,
        ),
        sa.Column("usdc_amount", sa.Numeric(precision=24, scale=12), nullable=False),
        sa.Column("ngn_amount", sa.Numeric(precision=24, scale=2), nullable=True),
        sa.Column("exchange_rate", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("rate_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rate_source", sa.String(length=64), nullable=True),
        sa.Column("off_ramp_provider", sa.String(length=64), nullable=True),
        sa.Column("off_ramp_ref", sa.String(length=255), nullable=True),
        sa.Column("destination_ref", sa.String(length=255), nullable=True),
        sa.Column("retry_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_retries", sa.Integer(), server_default="5", nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("initiated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw_result", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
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
            ["provider_id"],
            ["providers.id"],
            name=op.f("fk_ngn_payouts_provider_id_providers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ngn_payouts")),
    )
    op.create_index(op.f("ix_ngn_payouts_provider_id"), "ngn_payouts", ["provider_id"])
    op.create_index(op.f("ix_ngn_payouts_payout_state"), "ngn_payouts", ["payout_state"])
    op.create_index(op.f("ix_ngn_payouts_off_ramp_ref"), "ngn_payouts", ["off_ramp_ref"])
    op.create_index(op.f("ix_ngn_payouts_status"), "ngn_payouts", ["status"])

    op.create_table(
        "ngn_payout_sources",
        sa.Column("id", sa.UUID(as_uuid=False), primary_key=True, nullable=False),
        sa.Column("payout_id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("transaction_id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("usdc_amount", sa.Numeric(precision=24, scale=12), nullable=False),
        sa.Column("onchain_tx_hash", sa.String(length=128), nullable=True),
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
            ["payout_id"],
            ["ngn_payouts.id"],
            name=op.f("fk_ngn_payout_sources_payout_id_ngn_payouts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["transactions.id"],
            name=op.f("fk_ngn_payout_sources_transaction_id_transactions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ngn_payout_sources")),
        sa.UniqueConstraint(
            "payout_id",
            "transaction_id",
            name="uq_ngn_payout_sources_payout_tx",
        ),
    )
    op.create_index(
        op.f("ix_ngn_payout_sources_payout_id"),
        "ngn_payout_sources",
        ["payout_id"],
    )
    op.create_index(
        op.f("ix_ngn_payout_sources_transaction_id"),
        "ngn_payout_sources",
        ["transaction_id"],
    )


def downgrade() -> None:
    op.drop_table("ngn_payout_sources")
    op.drop_table("ngn_payouts")
    op.drop_index(op.f("ix_transactions_bridge_state"), table_name="transactions")
    op.drop_column("transactions", "bridge_state")
    op.drop_index(op.f("ix_providers_settlement_preference"), table_name="providers")
    op.drop_column("providers", "ngn_account_name")
    op.drop_column("providers", "ngn_destination_ref")
    op.drop_column("providers", "settlement_preference")
