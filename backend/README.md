# Backend

FastAPI service. Python 3.11+.

```
pip install -e ".[dev]"
cp .env.example .env              # local settings
docker compose up -d              # from the repo root: Postgres 16 + MinIO
uvicorn app.main:app --reload
python -m pytest
python -m ruff check .
```

Routers: every module in `app/routers/` must expose `router`; `app/main.py`
includes them automatically (a module without `router` makes startup fail).
