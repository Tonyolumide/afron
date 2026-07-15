"""Reset public schema on a Postgres URL (Railway recovery).

Usage:
  set DATABASE_PUBLIC_URL=postgresql://...
  python scripts/reset_public_schema.py
"""
from __future__ import annotations

import asyncio
import os
import ssl
import sys
from urllib.parse import urlparse

import asyncpg


async def main() -> None:
    url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
    if not url:
        print("DATABASE_URL or DATABASE_PUBLIC_URL required", file=sys.stderr)
        sys.exit(1)
    if url.startswith("postgresql+asyncpg://"):
        url = "postgresql://" + url[len("postgresql+asyncpg://") :]
    elif url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]

    host = (urlparse(url).hostname or "").lower()
    if host in {"localhost", "127.0.0.1"} or host.endswith(".railway.internal"):
        ssl_arg: ssl.SSLContext | bool = False
    else:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ssl_arg = ctx

    print(f"connecting host={host} ssl={ssl_arg is not False}")
    conn = await asyncpg.connect(url, ssl=ssl_arg)
    try:
        types = await conn.fetch(
            """
            SELECT t.typname
            FROM pg_type t
            JOIN pg_namespace n ON n.oid = t.typnamespace
            WHERE n.nspname = 'public' AND t.typtype = 'e'
            ORDER BY 1
            """
        )
        tables = await conn.fetch(
            """
            SELECT tablename FROM pg_tables
            WHERE schemaname = 'public'
            ORDER BY 1
            """
        )
        print("enums", [r["typname"] for r in types])
        print("tables", [r["tablename"] for r in tables])
        await conn.execute("DROP SCHEMA public CASCADE")
        await conn.execute("CREATE SCHEMA public")
        await conn.execute("GRANT ALL ON SCHEMA public TO postgres")
        await conn.execute("GRANT ALL ON SCHEMA public TO public")
        print("schema reset ok")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
