"""Add x402 settlement fields to transactions

Revision ID: 20260713_0002
Revises: 20260713_0001
Create Date: 2026-07-13

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260713_0002"
down_revision: Union[str, None] = "20260713_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column("payload_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("payment_payload_json", sa.Text(), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("onchain_tx_hash", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("request_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("payment_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("settlement_error", sa.Text(), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("direction", sa.String(length=16), nullable=True),
    )
    op.create_index(op.f("ix_transactions_payload_hash"), "transactions", ["payload_hash"])
    op.create_index(op.f("ix_transactions_onchain_tx_hash"), "transactions", ["onchain_tx_hash"])
    op.create_index(op.f("ix_transactions_direction"), "transactions", ["direction"])
    op.create_unique_constraint(
        "uq_transactions_payload_hash",
        "transactions",
        ["payload_hash"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_transactions_payload_hash", "transactions", type_="unique")
    op.drop_index(op.f("ix_transactions_direction"), table_name="transactions")
    op.drop_index(op.f("ix_transactions_onchain_tx_hash"), table_name="transactions")
    op.drop_index(op.f("ix_transactions_payload_hash"), table_name="transactions")
    op.drop_column("transactions", "direction")
    op.drop_column("transactions", "settlement_error")
    op.drop_column("transactions", "confirmed_at")
    op.drop_column("transactions", "payment_at")
    op.drop_column("transactions", "request_at")
    op.drop_column("transactions", "onchain_tx_hash")
    op.drop_column("transactions", "payment_payload_json")
    op.drop_column("transactions", "payload_hash")
