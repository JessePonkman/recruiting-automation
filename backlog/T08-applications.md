# T08: Applications and stage transitions
Depends on: T05, T07

- `POST /applications` {candidate_id, position_id, source, referrer?}: creates with `stage='new'`, `scoring_status='pending'`. 409 on duplicate pair; 422 if position is closed; `referrer` required iff source=referral.
- `GET /applications?position_id=&stage=` and `GET /applications/{id}`.
- `POST /applications/{id}/stage` {to_stage, reason?}: moves the stage and writes a `stage_event` (from, to, user, reason, timestamp) in the same transaction. Allowed moves: any pipeline stage to `rejected`; otherwise forward along `scored -> shortlisted -> interview -> offer -> hired`; `below_threshold -> shortlisted` is the HR override and REQUIRES a reason. Other moves return 422.

Acceptance criteria
1. Each rule above has a test, including that a failed transition writes no event.
2. `stage_event` rows are append-only (no update/delete endpoint).
3. Creating the application is what makes it eligible for scoring (the T13 worker picks up `pending`).
