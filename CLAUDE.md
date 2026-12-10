# AI dev team

Subagents live in `.claude/agents/`. Pipeline: planner → tester (red) → implementer → reviewer → tester (green) → pr-creator → deployer. Run `/dev-team <task>` for the full pipeline or `/dev-team-batch a ;; b` for parallel tasks. Run `/dev-team-test <branch|PR|feature>` to QA a branch as a user: it enters that branch's worktree, runs `scripts/qa.sh up` (isolated DB/bucket/ports, throwaway login), drives the app, reports, and leaves it running until you say stop (`scripts/qa.sh down`). Guardrails are hooks in `.claude/hooks/`, not just prompts. Harness regression tasks live in `evals/` (see `evals/run.sh`).

## Project commands
Build, lint (+typecheck), format, test, dependency audit: set them in `.claude/project.env` (single source for hooks, agents and evals).
- Run / e2e check: `docker compose up -d` then `uvicorn app.main:app` (backend/) and `npm run dev` (frontend/). Details in README after T01.
- Deploy (staging): no staging environment; prod only.
- Deploy (prod): `scripts/deploy-gcp.sh` (see DEPLOY.md; smoke with `scripts/smoke.sh`).

## Conventions
- Test first: tests are written (and seen failing for the right reason) before code. Tests assert behavior through the public interface, never implementation.
- Smallest diff that works; subtract before you add; reuse existing code before adding new (ponytail skill, vendored in `.claude/skills/`).
- Long changes are never blocked, but must be very well justified (`plan.json` → `justification`, repeated in the PR body).
- Never commit secrets; new dependencies must be in the plan. Hooks scan before commit/push and audit dependencies before push and deploy.
- Never commit to the default branch; never force-push; humans merge PRs.
- Agents persist state in `.dev-team/<slug>/` (`plan.json`, `progress.md`); read it before starting.
- Report results faithfully: failing tests/checks are reported with output, never hidden.

- Python quality trifecta on changed files: crapper (every function CRAP < 10) and dryer (no duplication at similarity >= 0.8) gate the implementer; mutator (kill survivors, delete dead code) runs in the tester's GREEN phase. Configure in `.claude/project.env` (`QUALITY_TOOLS`, `CRAP_MAX`, `DRY_THRESHOLD`; set `QUALITY_TOOLS=""` for non-Python projects). Each tool creates a `.venv` in its `tools/` folder on first run, and crapper installs `coverage`/`pytest` into the project's interpreter if missing.

## Project: recruiting automation
- Spec, data model and tickets: `backlog/README.md` and `backlog/Txx-*.md`. The ticket text is the task; its acceptance criteria are the `verify` checks.
- Backend `backend/` (FastAPI, SQLAlchemy 2, Alembic, pytest, ruff). Frontend `frontend/` (Vite, React, TS, Vitest).
- Parallel agents share one docker-compose Postgres/MinIO: tests MUST create a uniquely named database (random suffix) and bucket per test session and drop them after. Never use fixed names or ports other than the compose ones.
- Never call the real Anthropic API or IMAP in tests; mock them.
- Each ticket touches only what it lists. If you need something owned by another ticket, stop and report instead of building it.

## Third-party
- `.claude/skills/ponytail*` are vendored from the MIT-licensed ponytail plugin (see `THIRD_PARTY/ponytail-LICENSE`).
- `tools/{crapper,dryer,mutator}` are vendored, unmodified, from unclebob's 0BSD repos at the commits pinned in `THIRD_PARTY/unclebob-tools.md`.

## Lessons
Rules learned from past reviews. Appended by `/dev-team` with the owner's approval; every agent reads this section.
- Don't build a fresh instance in production code to dodge cached state (`@lru_cache`) that tests left behind; clear the cache in a test fixture (or use `app.dependency_overrides`) instead.
- To wait for a lock in a Postgres test, poll `pg_stat_activity` from an AUTOCOMMIT connection: inside one transaction it returns a cached snapshot, so the wait is never seen.
- A test for a row lock must have a competing transaction actually holding the lock at that moment; if the competitor commits first, the lock is never exercised (mutation testing will show `with_for_update` surviving).
- In frontend tests, stub every request a page makes (e.g. the CV fetch on `CandidateDetailPage`), not only the one under test: an unstubbed call can render its own `role="alert"` (CvViewer's 404) and make `getByRole('alert')` ambiguous.
- A FastAPI endpoint that calls a blocking provider or network client must be a plain `def` (or use `run_in_threadpool`), never an `async def` calling it directly.
- Test fakes for LangChain replies must include plain-string content (a str, and str parts in lists), not only object or dict blocks, or parsing bugs on real replies go unseen.
- Judge scope and size against the branch's real base (`origin/main`) when local `main` is stale. `merge-base HEAD main` counts files that are already merged.
- After `TestClient.post()` returns, the database already includes whatever the background task committed during that call. A query at that point cannot still show the pre-scoring row.
- Check a deploy runbook command against the real CLI help or a dry run before approval, and give every service account that touches a resource an explicit IAM grant. Name-grep tests on the doc catch neither.
- When a runbook passes a secret by name (`docker run -e VAR`), export it inside a subshell so the child sees it and the operator's shell does not keep it.
- `docker run` does not deliver piped stdin unless `-i` is set, and `-t` makes a password prompt read the terminal instead of the pipe.
- When a matching rule is removed, re-point or delete every test that still sets up the old trigger. Otherwise the test passes through the "nothing matched" path and no longer covers what its name claims.
- A test that a path does not call drain must enter that path, and it must leave a pending row that drain would change. An early return on an empty queue hides the bug.
- Scope and quality checks diff against local `main`. When that ref is behind `origin/main`, judge the change against the branch parent, and run mutation only on the files this task changed.
- Vendored quality-tool environments need `tree-sitter-language-pack==1.29.0`. The mutator environment has no pytest, so mutation has to call the project interpreter by an absolute path.
- A blank `KEY=` in an env example is a set empty string after copy, not the code's default.
