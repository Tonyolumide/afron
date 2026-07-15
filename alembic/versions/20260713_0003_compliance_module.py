"""compliance module: state machine fields, provider onboarding columns

Revision ID: 20260713_0003
Revises: 20260713_0002
Create Date: 2026-07-13

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260713_0003"
down_revision: Union[str, None] = "20260713_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- providers: onboarding / compliance mirror ---
    op.add_column("providers", sa.Column("legal_name", sa.String(length=255), nullable=True))
    op.add_column("providers", sa.Column("jurisdiction", sa.String(length=8), nullable=True))
    op.add_column(
        "providers",
        sa.Column("business_registration_ref", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "providers",
        sa.Column(
            "compliance_state",
            sa.String(length=32),
            server_default="pending_review",
            nullable=False,
        ),
    )
    op.add_column(
        "providers",
        sa.Column("compliance_cleared_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(op.f("ix_providers_compliance_state"), "providers", ["compliance_state"])

    # --- compliance_checks: broaden subject + state machine ---
    op.alter_column(
        "compliance_checks",
        "transaction_id",
        existing_type=sa.UUID(as_uuid=False),
        nullable=True,
    )
    op.add_column(
        "compliance_checks",
        sa.Column("provider_id", sa.UUID(as_uuid=False), nullable=True),
    )
    op.add_column(
        "compliance_checks",
        sa.Column("agent_id", sa.UUID(as_uuid=False), nullable=True),
    )
    op.add_column(
        "compliance_checks",
        sa.Column(
            "compliance_state",
            sa.String(length=32),
            server_default="pending_review",
            nullable=False,
        ),
    )
    op.add_column(
        "compliance_checks",
        sa.Column("screening_provider", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "compliance_checks",
        sa.Column("risk_score", sa.Integer(), nullable=True),
    )
    op.add_column(
        "compliance_checks",
        sa.Column(
            "blocks_settlement",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "compliance_checks",
        sa.Column("reviewed_by", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "compliance_checks",
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "compliance_checks",
        sa.Column("review_notes", sa.Text(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_compliance_checks_provider_id_providers"),
        "compliance_checks",
        "providers",
        ["provider_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        op.f("fk_compliance_checks_agent_id_agents"),
        "compliance_checks",
        "agents",
        ["agent_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_compliance_checks_provider_id"),
        "compliance_checks",
        ["provider_id"],
    )
    op.create_index(op.f("ix_compliance_checks_agent_id"), "compliance_checks", ["agent_id"])
    op.create_index(
        op.f("ix_compliance_checks_compliance_state"),
        "compliance_checks",
        ["compliance_state"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_compliance_checks_compliance_state"), table_name="compliance_checks")
    op.drop_index(op.f("ix_compliance_checks_agent_id"), table_name="compliance_checks")
    op.drop_index(op.f("ix_compliance_checks_provider_id"), table_name="compliance_checks")
    op.drop_constraint(
        op.f("fk_compliance_checks_agent_id_agents"),
        "compliance_checks",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_compliance_checks_provider_id_providers"),
        "compliance_checks",
        type_="foreignkey",
    )
    op.drop_column("compliance_checks", "review_notes")
    op.drop_column("compliance_checks", "reviewed_at")
    op.drop_column("compliance_checks", "reviewed_by")
    op.drop_column("compliance_checks", "blocks_settlement")
    op.drop_column("compliance_checks", "risk_score")
    op.drop_column("compliance_checks", "screening_provider")
    op.drop_column("compliance_checks", "compliance_state")
    op.drop_column("compliance_checks", "agent_id")
    op.drop_column("compliance_checks", "provider_id")
    op.alter_column(
        "compliance_checks",
        "transaction_id",
        existing_type=sa.UUID(as_uuid=False),
        nullable=False,
    )

    op.drop_index(op.f("ix_providers_compliance_state"), table_name="providers")
    op.drop_column("providers", "compliance_cleared_at")
    op.drop_column("providers", "compliance_state")
    op.drop_column("providers", "business_registration_ref")
    op.drop_column("providers", "jurisdiction")
    op.drop_column("providers", "legal_name")
