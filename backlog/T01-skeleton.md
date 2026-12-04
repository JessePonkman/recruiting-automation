# T01: Backend skeleton and local dev environment
Depends on: step 0 in README.md

Create the `backend/` FastAPI project (Python 3.11, `pyproject.toml`, ruff, pytest) and a root `docker-compose.yml`
with Postgres 16 and MinIO. Settings come from env via pydantic-settings (`DATABASE_URL`, `S3_*`, `ANTHROPIC_API_KEY`, `JWT_SECRET`);
provide `.env.example`. Add CORS for the frontend dev origin (configurable).

Acceptance criteria
1. `docker compose up -d` starts Postgres and MinIO.
2. `GET /health` returns 200 `{"status":"ok"}`; a test covers it.
3. `.claude/project.env` test/lint commands run green on the skeleton.
4. No secrets committed; `.env` is git-ignored.
Out of scope: models, auth, any business endpoint.
