"""Railway / hosted DATABASE_URL normalization + SSL policy."""

from app.core.db_url import (
    database_host,
    engine_connect_args,
    normalize_database_url,
    should_use_ssl,
)


def test_postgres_scheme_becomes_asyncpg() -> None:
    url = normalize_database_url(
        "postgresql://user:pass@host.railway.app:5432/railway"
    )
    assert url.startswith("postgresql+asyncpg://")
    # SSL not forced into query (asyncpg uses connect_args)
    assert "ssl=" not in url


def test_postgres_short_scheme() -> None:
    url = normalize_database_url("postgres://user:pass@host.example:5432/db")
    assert url.startswith("postgresql+asyncpg://")


def test_strips_sslmode_query() -> None:
    url = normalize_database_url(
        "postgresql://user:pass@db.example:5432/db?sslmode=require"
    )
    assert "sslmode" not in url
    assert url.startswith("postgresql+asyncpg://")


def test_localhost_no_ssl() -> None:
    url = "postgresql+asyncpg://bridge:bridge@localhost:5432/agent_bridge"
    assert should_use_ssl(url) is False
    assert engine_connect_args(url) == {}


def test_railway_private_no_ssl() -> None:
    url = normalize_database_url(
        "postgresql://user:pass@postgres.railway.internal:5432/railway"
    )
    assert should_use_ssl(url) is False
    assert engine_connect_args(url) == {}


def test_railway_public_proxy_uses_ssl() -> None:
    url = normalize_database_url(
        "postgresql://user:pass@maglev.proxy.rlwy.net:12345/railway"
    )
    assert should_use_ssl(url) is True
    assert "ssl" in engine_connect_args(url)


def test_database_host() -> None:
    assert database_host("postgresql+asyncpg://u:p@db.example:5432/x") == "db.example"
