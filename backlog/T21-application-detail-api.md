# T21: Application detail API (scores, highlights, stage history)
Depends on: T14

Follow-up to T18: its page shows "Not available from API yet" for scores and stage history, because the backend view (`_view` in `app/routers/applications.py`) returns only `id, candidate_id, position_id, source, referrer, stage, scoring_status`. The database columns already exist; only the response leaves them out.

`GET /api/applications/{id}` (and the list) also return: `score_hard`, `score_soft`, `score_cultural`, `score_rationale`, `scoring_error`, `weighted_score`, `passed`, `highlights`. `GET /api/applications/{id}` also returns `stage_events: [{id, from_stage, to_stage, by_user, reason, at}]`, oldest first, where `by_user` is the actor's email (null for system events).

Field names must match what the T18 frontend already reads (`frontend/src`); no frontend change should be needed beyond removing the not-available fallbacks if they become dead code.

Acceptance criteria
1. API tests: a scored application returns all score fields, `passed` and `highlights`; an unscored one returns them as null.
2. Stage history lists every event with actor email, reason and timestamp; system events have `by_user: null`.
3. The T18 detail page renders scores, pass/fail and stage history against the real backend (component tests updated to the real payload shape).
