# Scripts

## `seed_demo.py`

Idempotent investor-demo seed for Afron.

```bash
# from repo root, venv active, DATABASE_URL pointing at your DB
python scripts/seed_demo.py
python scripts/seed_demo.py --reset
```

Does **not** use mainnet funds or real compliance vendors — mock labels only.
