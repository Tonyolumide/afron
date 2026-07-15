"""Railway / hosted DATABASE_URL normalization."""

from app.core.config import normalize_database_url


def test_postgres_scheme_becomes_asyncpg() -> None:
    url = normalize_database_url(
        "postgresql://user:pass@host.railway.app:5432/railway"
    )
    assert url.startswith("postgresql+asyncpg://")
    assert "ssl=require" in url


def test_postgres_short_scheme() -> None:
    url = normalize_database_url("postgres://user:pass@host.example:5432/db")
    assert url.startswith("postgresql+asyncpg://")
    assert "ssl=require" in url


def test_localhost_no_forced_ssl() -> None:
    url = normalize_database_url(
        "postgresql+asyncpg://bridge:bridge@localhost:5432/agent_bridge"
    )
    assert "ssl" not in url
