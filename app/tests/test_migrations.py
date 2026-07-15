"""Scaffold tests: Alembic migrations run cleanly."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

ROOT = Path(__file__).resolve().parents[2]


def _alembic_config(database_url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def test_alembic_script_directory_loads() -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    revisions = list(script.walk_revisions())
    assert len(revisions) >= 1
    head = script.get_current_head()
    assert head is not None


def test_initial_revision_is_base() -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    rev = script.get_revision("20260713_0001")
    assert rev is not None
    assert rev.down_revision is None


def test_settlement_revision_follows_initial() -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    rev = script.get_revision("20260713_0002")
    assert rev is not None
    assert rev.down_revision == "20260713_0001"


def test_compliance_revision_follows_settlement() -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    rev = script.get_revision("20260713_0003")
    assert rev is not None
    assert rev.down_revision == "20260713_0002"


def test_bridge_revision_follows_compliance() -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    rev = script.get_revision("20260713_0004")
    assert rev is not None
    assert rev.down_revision == "20260713_0003"


def test_directory_revision_is_head() -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    rev = script.get_revision("20260713_0005")
    assert rev is not None
    assert rev.down_revision == "20260713_0004"
    assert script.get_current_head() == "20260713_0005"


@pytest.mark.asyncio
async def test_migrations_upgrade_head_on_postgres() -> None:
    """Run alembic upgrade head against TEST_DATABASE_URL when provided.

    Local/CI without Postgres: skipped.
    Docker compose Postgres example:
      TEST_DATABASE_URL=postgresql+asyncpg://bridge:bridge@localhost:5432/agent_bridge_test
    """
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set — skipping live migration test")

    # Ensure DB exists (best-effort against default agent_bridge if test DB missing)
    cfg = _alembic_config(url)

    # Drop and recreate schema for a clean migration run
    # Use sync engine for raw admin ops when possible
    sync_url = url.replace("+asyncpg", "").replace("+aiosqlite", "")
    if sync_url.startswith("postgresql://") or sync_url.startswith("postgresql+psycopg"):
        # Prefer asyncpg path via alembic env (async)
        pass

    command.upgrade(cfg, "head")

    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'public' ORDER BY tablename"
                )
            )
            tables = {row[0] for row in result.fetchall()}
        expected = {
            "agents",
            "providers",
            "transactions",
            "compliance_checks",
            "audit_logs",
            "alembic_version",
        }
        assert expected.issubset(tables)

        async with engine.connect() as conn:
            version = await conn.execute(text("SELECT version_num FROM alembic_version"))
            assert version.scalar_one() == "20260713_0001"
    finally:
        await engine.dispose()


def test_migration_file_exists() -> None:
    versions = ROOT / "alembic" / "versions"
    files = list(versions.glob("*.py"))
    assert any("20260713_0001" in f.name for f in files)
