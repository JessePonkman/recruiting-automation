# T20: Reset scoring stuck in `running`
Depends on: T13

Follow-up to T13 acceptance criterion 2, left open when T13 merged. The `application` table has no time to judge "stuck" from, so a worker that dies mid-score (kill, OOM, Ctrl-C) leaves the row in `running` forever. Rescore refuses `running` (409), so only manual SQL recovers it.

Add a nullable `scoring_started_at` (timestamptz) column to `application` (new Alembic migration, model updated). The worker sets it when it claims a row. Before each claim, the worker resets rows in `running` whose `scoring_started_at` is older than 10 minutes (configurable) back to `pending`.

Acceptance criteria
1. Migration upgrades and downgrades cleanly; models still match the migration.
2. Stuck-job reset tested with a faked clock: a row claimed 11 min ago is reset and re-scored; one claimed 9 min ago is left alone.
3. Two workers resetting at the same time never score the same application twice (extend the existing concurrency test).
