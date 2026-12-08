# Recruiting automation: MVP backlog

Each `Txx-*.md` is one self-contained task for `/dev-team` in the ai-dev-team harness.
Run one: `/dev-team "$(cat backlog/T05-candidate-upload.md)"`.
Independent tickets can go through `/dev-team-batch`, joined with `;;`. Respect `Depends on`.

## Step 0 (manual, before T01)
`git init` + one commit, copy `.claude/`, `CLAUDE.md`, `tools/`, `THIRD_PARTY/` from ai-dev-team, set `.claude/project.env`
(`ruff`, `pytest`; leave QUALITY_TOOLS on for Python). Open PRs with the right `gh` account active (JessePonkman).

## Stack
FastAPI, SQLAlchemy 2 + Alembic, Postgres, React (Vite, TypeScript), S3 API blob (MinIO local, Cloudflare R2 cloud),
LLM via LangChain (default Google Gemini, Anthropic optional). Python 3.11+. No Celery/Redis: DB-polling worker.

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

## Dependencies (a ticket starts when all its deps are MERGED to main)
| Ticket | Depends on |
|---|---|
| T01 skeleton | none |
| T02 schema | T01 |
| T03 auth | T02 |
| T04 blob storage | T01 |
| T05 candidate upload | T03, T04 |
| T06 bulk upload | T05 |
| T07 positions | T03 |
| T08 applications | T05, T07 |
| T09 email ingestion | T05 |
| T10 CV text + LLM client | T04 |
| T11 scoring | T10, T08 |
| T12 threshold | T11 |
| T13 scoring worker | T12 |
| T14 highlights | T12 |
| T15 frontend scaffold | T01 |
| T16 UI positions/candidates | T15, T07, T06 |
| T17 UI pipeline | T16, T08 |
| T18 UI application detail | T17, T14 |
| T22 pre-deploy hardening | T09, T13, T14 |
| T19 deploy | all |
| T20 stuck scoring reset | T13 |
| T21 application detail API | T14 |

## Waves (earliest start)
1. T01
2. T02, T04, T15
3. T03, T10
4. T05, T07
5. T06, T08, T09
6. T11, T16
7. T12, T17
8. T13, T14
9. T18, T20, T21
10. T19

Critical path: T01 > T02 > T03 > T05 > T08 > T11 > T12 > T14 > T18 > T19.
