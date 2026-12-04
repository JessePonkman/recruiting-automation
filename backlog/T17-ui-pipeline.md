# T17: Pipeline board
Depends on: T16, T08

Per-position board with a column per stage, application cards showing candidate name, source, the three scores and weighted score, and a scoring status badge (pending/running/failed with a rescore button).
Moving a card calls the stage endpoint; moves the API rejects are reverted with the error shown. Moving out of `below_threshold` prompts for a reason.
Add-candidate-to-position dialog (choose candidate, source, referrer when referral).

Acceptance criteria
1. Illegal move is reverted and explained; override asks for a reason and sends it.
2. Cards poll or refresh while any application is pending/running.
3. Component tests for the move rollback and the reason prompt.
