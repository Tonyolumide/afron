#!/bin/sh
# Railway / Docker entrypoint: migrate then serve on $PORT
set -e

PORT="${PORT:-8000}"

echo "[afron] starting entrypoint (PORT=${PORT})"
echo "[afron] running alembic upgrade head..."
if ! alembic upgrade head; then
  echo "[afron] ERROR: migrations failed — check DATABASE_URL is linked to this service"
  echo "[afron] DATABASE_URL host (redacted): $(python -c "from app.core.db_url import database_host, normalize_database_url; from app.core.config import get_settings; print(database_host(normalize_database_url(get_settings().database_url)) or 'MISSING')" 2>/dev/null || echo unknown)"
  exit 1
fi

echo "[afron] migrations ok — starting uvicorn"
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT}"
