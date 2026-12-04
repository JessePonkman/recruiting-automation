# T13: Scoring worker
Depends on: T12

A loop `python -m app.worker` that claims one application with `scoring_status='pending'` using `SELECT ... FOR UPDATE SKIP LOCKED`, sets `running`,
runs scoring, and sleeps when idle (configurable interval). Applications stuck in `running` for >10 min are reset to `pending`.
Failed ones can be re-queued with `POST /applications/{id}/rescore` (sets `pending`, clears error).
# ponytail: single-process polling, move to a real queue if throughput needs it.

Acceptance criteria
1. Two workers on the same DB never process the same application (test with concurrent claims).
2. Stuck-job reset tested with a faked clock.
3. `rescore` is auth-protected and only allowed from `failed` or `done`.
