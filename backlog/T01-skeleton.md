# T01: Backend skeleton and local dev environment
Depends on: step 0 in README.md

Create the `backend/` FastAPI project (Python 3.11, `pyproject.toml`, ruff, pytest) and a root `docker-compose.yml`
with Postgres 16 and MinIO. Settings come from env via pydantic-settings (`DATABASE_URL`, `S3_*`, `ANTHROPIC_API_KEY`, `JWT_SECRET`);
provide `.env.example`. Add CORS for the frontend dev origin (configurable).

Routers: each module in `app/routers/` exposes `router`; `main.py` auto-includes every one (pkgutil), so later tickets never edit `main.py`.
Also add `backend/` dev deps so `python -m ruff` and `python -m pytest` work (document `pip install -e ".[dev]"` in a README).

Acceptance criteria
1. `docker compose up -d` starts Postgres and MinIO.
2. `GET /health` returns 200 `{"status":"ok"}`; a test covers it.
3. `.claude/project.env` test/lint commands run green on the skeleton.
4. Dropping a new file in `app/routers/` with a `router` is served without editing `main.py` (test).
5. No secrets committed; `.env` is git-ignored.
Out of scope: models, auth, any business endpoint.
