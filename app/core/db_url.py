"""Database URL helpers for Railway / Neon / local Docker."""

from __future__ import annotations

import ssl
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse


def normalize_database_url(url: str) -> str:
    """Convert hosted Postgres URLs to SQLAlchemy asyncpg form.

    Railway injects e.g. postgresql://user:pass@host:5432/railway
    We need postgresql+asyncpg://...

    Does NOT force SSL into the query string (asyncpg rejects libpq sslmode
    and often mishandles ssl=require). SSL is applied via connect_args.
    """
    if not url:
        return url
    raw = url.strip().strip('"').strip("'")

    if raw.startswith("postgres://"):
        raw = "postgresql+asyncpg://" + raw[len("postgres://") :]
    elif raw.startswith("postgresql://") and "+asyncpg" not in raw.split("://", 1)[0]:
        raw = "postgresql+asyncpg://" + raw[len("postgresql://") :]
    elif raw.startswith("postgresql+psycopg2://"):
        raw = "postgresql+asyncpg://" + raw[len("postgresql+psycopg2://") :]
    elif raw.startswith("postgresql+psycopg://"):
        raw = "postgresql+asyncpg://" + raw[len("postgresql+psycopg://") :]

    # Strip libpq-only / ambiguous SSL query keys; we handle SSL in connect_args
    parsed = urlparse(raw)
    if parsed.query:
        q = dict(parse_qsl(parsed.query, keep_blank_values=True))
        for key in list(q):
            if key.lower() in {"ssl", "sslmode", "channel_binding"}:
                q.pop(key, None)
        raw = urlunparse(parsed._replace(query=urlencode(q) if q else ""))

    return raw


def database_host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def should_use_ssl(url: str) -> bool:
    """Whether to enable TLS for asyncpg.

    - localhost / docker service names: no
    - Railway *private* DNS (*.railway.internal): usually no TLS
    - Railway public proxy / Neon / other cloud hosts: yes
    """
    host = database_host(url)
    if not host or host in {"localhost", "127.0.0.1", "postgres", "db"}:
        return False
    if host.endswith(".railway.internal"):
        return False
    if host.endswith(".rlwy.net") or "railway.app" in host:
        return True
    # Default: TLS for anything that looks remote
    return True


def engine_connect_args(url: str) -> dict[str, Any]:
    """connect_args for create_async_engine (asyncpg)."""
    if not should_use_ssl(url):
        return {}
    # Railway public proxy + most cloud Postgres require TLS
    ctx = ssl.create_default_context()
    # Some managed proxies use certs that don't match hostname perfectly
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return {"ssl": ctx}
