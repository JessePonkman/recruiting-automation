# Recruiting automation: MVP backlog

Each `Txx-*.md` is one self-contained task for `/dev-team` in the ai-dev-team harness.
Run one: `/dev-team "$(cat backlog/T05-candidate-upload.md)"`.
Independent tickets can go through `/dev-team-batch`, joined with `;;`. Respect `Depends on`.

## Step 0 (manual, before T01)
`git init` + one commit, copy `.claude/`, `CLAUDE.md`, `tools/`, `THIRD_PARTY/` from ai-dev-team, set `.claude/project.env`
(`ruff`, `pytest`; leave QUALITY_TOOLS on for Python). Open PRs with the right `gh` account active (JessePonkman).

## Stack
FastAPI, SQLAlchemy 2 + Alembic, Postgres, React (Vite, TypeScript), S3 API blob (MinIO local, Cloudflare R2 cloud),
Anthropic API for scoring. Python 3.11+. No Celery/Redis: DB-polling worker.

## Pipeline
ingest -> score 3 planes vs JD (from CV text) -> threshold -> highlights (passers only).
Normalized CV is OUT of the MVP.

## Data model
- `user`: id, email (unique), password_hash, created_at
- `candidate`: id, full_name, email (unique, normalized lowercase, nullable), phone, linkedin_url (unique, nullable),
  cv_blob_key, cv_sha256 (unique), cv_kind enum(raw|normalized; only `raw` used for now), cv_uploaded_at, created_at
- `position`: id, title, jd_text, values_profile (text; company values used for cultural fit), status enum(open|closed),
  scoring_config JSONB `{weights:{hard,soft,cultural}, hard_floor, threshold}`, created_at
- `application` (candidate N:N position): id, candidate_id, position_id, UNIQUE(candidate_id, position_id),
  source enum(linkedin|job_posting|email|manual|referral), referrer (nullable),
  stage enum(new|scored|below_threshold|shortlisted|interview|offer|hired|rejected),
  scoring_status enum(pending|running|done|failed), scoring_error,
  score_hard, score_soft, score_cultural (0-100, nullable), score_rationale JSONB, model_version,
  weighted_score, passed (bool, nullable), highlights JSONB `{strengths, weaknesses, summary, questions}`, created_at
- `stage_event`: id, application_id, from_stage, to_stage, by_user_id (nullable = system), reason, at

## Threshold rule
`passed = weighted_mean(hard,soft,cultural; weights) >= threshold AND score_hard >= hard_floor`.
Failing flags `below_threshold`, never deletes. HR can override with a reason (logged in `stage_event`).

## Order
T01 -> T02 -> (T03, T04) -> T05 -> (T06, T09); T07 (after T03); T08 (after T05, T07); T10 (after T04, T05) -> T11 (also T08) -> T12 -> (T13, T14); T15 (after T03) -> T16 -> T17 -> T18; T19 last.
