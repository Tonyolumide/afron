# Afron

**Agent-native compliance and settlement for African markets.**

Afron is the regional on-ramp that lets x402-enabled AI agents pay African data and service providers with identity, sanctions, and audit trails built for machine traffic — plus optional NGN payout for partners who want local currency rather than holding stablecoins.

See [docs/adr/0001-system-architecture.md](docs/adr/0001-system-architecture.md) for architecture decisions.

## Stack

| Layer | What’s in |
| --- | --- |
| API | FastAPI, Postgres, Redis, Alembic |
| Settlement | x402 (Base / EIP-3009), compliance gate, NGN bridge |
| Discovery | Provider directory + reputation |
| Web | React + TypeScript + Tailwind (landing + partner console) |

## Quick start (Docker)

```bash
docker compose up --build
```

- API: http://localhost:8000  
- Health: http://localhost:8000/api/v1/health  
- Docs: http://localhost:8000/docs  

Migrations run automatically on API container start (`alembic upgrade head`).

## Frontend

```bash
cd frontend
npm install
npm run dev
```

- Landing: http://localhost:5173  
- Partner console: http://localhost:5173/login  

Vite proxies `/api` to `http://127.0.0.1:8000`. Start the API first.

Dashboard login: `POST /api/v1/auth/dashboard/login` (email + optional `DASHBOARD_ACCESS_CODE`).

## Local API development

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
docker compose up postgres redis -d
alembic upgrade head
uvicorn app.main:app --reload
```

## Investor demo seed

With Postgres up and migrations applied:

```bash
python scripts/seed_demo.py
# re-seed cleanly:
python scripts/seed_demo.py --reset
```

Creates listed providers, completed settlements, NGN payouts, a flagged
compliance item, and recomputes reputation — so the landing page stats and
partner console trail look real.

Then:

1. `uvicorn app.main:app --reload`
2. `cd frontend && npm run dev`
3. Open http://localhost:5173 → login with any email → drill a transaction

## Tests

```bash
pytest
```

Optional live Postgres migration test:

```bash
set TEST_DATABASE_URL=postgresql+asyncpg://bridge:bridge@localhost:5432/agent_bridge
pytest app/tests/test_migrations.py -k postgres
```

## Auth

| Client | Scheme | Headers |
| --- | --- | --- |
| Agents (machines) | API key + HMAC-SHA256 | `X-API-Key`, `X-Timestamp`, `X-Signature` |
| Dashboard (humans) | JWT Bearer | `Authorization: Bearer <token>` |

Canonical HMAC message:

```
METHOD\nPATH\nTIMESTAMP\nSHA256(body)
```

## Environment

All config via env vars — see `.env.example`. Never commit secrets.

## Deploy on Railway

1. **New project** → Deploy from GitHub `Tonyolumide/afron` (API service).
2. **Add PostgreSQL** plugin to the same project.
3. On the **API service** → Variables:
   - Reference Postgres `DATABASE_URL` (Railway variable reference / “Add variable” → from Postgres service).  
     Afron rewrites `postgresql://` → `postgresql+asyncpg://` and enables SSL for remote hosts.
   - `JWT_SECRET_KEY` = long random string  
   - `APP_ENV` = `prod`  
   - `APP_NAME` = `Afron`  
   - Optional: `CORS_ORIGINS` = your frontend URL(s)  
   - Optional Redis: add Redis plugin and set `REDIS_URL` (otherwise redis shows `skipped` — fine).
4. **Start command** (if not using `railway.toml`):  
   `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`
5. Hit `/api/v1/health` — expect `"database":"ok"`, `"status":"ok"`.
6. Seed demo data from your laptop (use Railway’s public DB URL):  
   `DATABASE_URL=... python scripts/seed_demo.py`

If health shows `"database":"error"`, the API service does not have a working `DATABASE_URL` (not linked, wrong service, or migrations never ran).

## Product name

**Afron** — Africa + on-ramp. Tagline: *The agent-native compliance and settlement bridge for African markets.*
