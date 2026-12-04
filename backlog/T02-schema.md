# T02: Database schema and migrations
Depends on: T01

Implement SQLAlchemy 2 models and the first Alembic migration for `user`, `candidate`, `position`, `application`, `stage_event`
exactly as specified in README.md "Data model" (enums as Postgres enums, UNIQUE and FK constraints in the DB, not only in code).
Add a test fixture that runs migrations against a real Postgres (the compose one or testcontainers).

Acceptance criteria
1. `alembic upgrade head` on an empty DB creates all tables; `alembic downgrade base` removes them.
2. Tests prove: duplicate `application(candidate_id, position_id)` is rejected; duplicate `candidate.cv_sha256` and `candidate.email` are rejected; `stage` and `scoring_status` reject invalid values.
3. Deleting a candidate or position with applications is blocked (no cascade).
Out of scope: endpoints.
