"""Directory / Agent.market: provider catalog + reputation columns

Revision ID: 20260713_0005
Revises: 20260713_0004
Create Date: 2026-07-13

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260713_0005"
down_revision: Union[str, None] = "20260713_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "providers",
        sa.Column("category", sa.String(length=64), server_default="other", nullable=False),
    )
    op.add_column(
        "providers",
        sa.Column("price_usdc_per_call", sa.Numeric(precision=24, scale=12), nullable=True),
    )
    op.add_column(
        "providers",
        sa.Column("resource_url", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "providers",
        sa.Column("is_listed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "providers",
        sa.Column("listing_summary", sa.Text(), nullable=True),
    )
    op.add_column(
        "providers",
        sa.Column("reputation_score", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "providers",
        sa.Column("success_rate", sa.Numeric(precision=8, scale=6), nullable=True),
    )
    op.add_column(
        "providers",
        sa.Column("avg_response_ms", sa.Integer(), nullable=True),
    )
    op.add_column(
        "providers",
        sa.Column("total_transactions", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "providers",
        sa.Column("completed_transactions", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "providers",
        sa.Column("failed_transactions", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "providers",
        sa.Column("compliance_flag_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "providers",
        sa.Column("reputation_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(op.f("ix_providers_category"), "providers", ["category"])
    op.create_index(op.f("ix_providers_is_listed"), "providers", ["is_listed"])
    op.create_index(op.f("ix_providers_reputation_score"), "providers", ["reputation_score"])
    # Composite for common discovery filter: listed + category + reputation
    op.create_index(
        "ix_providers_directory_discovery",
        "providers",
        ["is_listed", "category", "reputation_score"],
    )


def downgrade() -> None:
    op.drop_index("ix_providers_directory_discovery", table_name="providers")
    op.drop_index(op.f("ix_providers_reputation_score"), table_name="providers")
    op.drop_index(op.f("ix_providers_is_listed"), table_name="providers")
    op.drop_index(op.f("ix_providers_category"), table_name="providers")
    op.drop_column("providers", "reputation_updated_at")
    op.drop_column("providers", "compliance_flag_count")
    op.drop_column("providers", "failed_transactions")
    op.drop_column("providers", "completed_transactions")
    op.drop_column("providers", "total_transactions")
    op.drop_column("providers", "avg_response_ms")
    op.drop_column("providers", "success_rate")
    op.drop_column("providers", "reputation_score")
    op.drop_column("providers", "listing_summary")
    op.drop_column("providers", "is_listed")
    op.drop_column("providers", "resource_url")
    op.drop_column("providers", "price_usdc_per_call")
    op.drop_column("providers", "category")
