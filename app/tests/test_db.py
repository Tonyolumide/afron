"""Scaffold tests: database connection and core model metadata."""

from __future__ import annotations

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import Base
from app.models import Agent, AuditLog, ComplianceCheck, Provider, Transaction
from app.core.enums import EntityStatus


@pytest.mark.asyncio
async def test_db_connection_works(db_session: AsyncSession) -> None:
    result = await db_session.execute(text("SELECT 1"))
    assert result.scalar_one() == 1


@pytest.mark.asyncio
async def test_core_tables_exist(db_engine) -> None:
    async with db_engine.connect() as conn:
        table_names = await conn.run_sync(
            lambda sync_conn: set(inspect(sync_conn).get_table_names())
        )
    expected = {
        "agents",
        "providers",
        "transactions",
        "compliance_checks",
        "audit_logs",
        "ngn_payouts",
        "ngn_payout_sources",
    }
    assert expected.issubset(table_names)


@pytest.mark.asyncio
async def test_can_insert_agent(db_session: AsyncSession) -> None:
    agent = Agent(
        name="test-agent",
        api_key_hash="a" * 64,
        hmac_secret="test-secret",
        status=EntityStatus.PENDING,
        is_active=True,
    )
    db_session.add(agent)
    await db_session.commit()
    await db_session.refresh(agent)

    assert agent.id is not None
    assert agent.created_at is not None
    assert agent.updated_at is not None
    assert agent.status == EntityStatus.PENDING


@pytest.mark.asyncio
async def test_entity_status_enum_values() -> None:
    assert {s.value for s in EntityStatus} == {
        "pending",
        "completed",
        "failed",
        "flagged",
    }


def test_all_models_have_timestamps_and_status() -> None:
    """Scaffold invariant: core domain tables expose timestamps + status columns."""
    from app.models.ngn_payout import NgnPayout

    for model in (Agent, Provider, Transaction, ComplianceCheck, AuditLog, NgnPayout):
        table = model.__table__
        assert "created_at" in table.c
        assert "updated_at" in table.c
        assert "status" in table.c
        assert table.name in Base.metadata.tables
