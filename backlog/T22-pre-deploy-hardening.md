# T22: Pre-deploy hardening
Depends on: T09, T13, T14

Follow-ups from the T01-T18 merge review, fixed before deploying. Each has a behavior test.

1. LLM model: `LLM_MODEL` defaults to `claude-sonnet-5-5`; an empty value raises `LLMError` before any call.
2. Bucket at startup: the app lifespan calls `ensure_bucket()` (a no-op unless `S3_CREATE_BUCKET=true`).
3. CLI `create_user` rejects an empty password (exit 1, no user created).
4. Position weights whose sum overflows to infinity return 422.
5. Anthropic SDK errors (connection, timeout, rate limit) become `LLMError`, so the highlights endpoint returns 502 and scoring records `failed`.
6. The email worker skips a message that vanishes between SEARCH and FETCH, with a warning.
7. Stage races: scoring re-reads the stage under a row lock and only advances from `new`; HR stage moves lock the row before checking the transition.

Acceptance criteria
1. Every item above has a test that fails without the change and passes with it.
2. Full backend suite, ruff check and ruff format are clean.

Out of scope: highlight generation when HR moves the stage during scoring; provisioning (T19).
