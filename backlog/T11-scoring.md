# T11: Three-plane scoring
Depends on: T10, T08

`score_application(application_id)`: loads CV text, position `jd_text` and `values_profile`, calls the LLM wrapper once with a rubric prompt, and stores
`score_hard`, `score_soft`, `score_cultural` (integers 0-100), `score_rationale` (per plane: score, evidence quotes from the CV, gaps), `model_version`.
Rubric prompt requirements (put the prompt in its own file): anchored scale (0-20 none, 21-40 weak, 41-60 partial, 61-80 good, 81-100 strong);
score only from evidence in the CV; ignore name, gender, age, photo, nationality and similar attributes; cultural fit is judged ONLY against `values_profile`
and is scored null with the rationale "no values profile" if it is empty (then treated per T12).
Sets `scoring_status='done'`, stage `scored`, and writes a `stage_event` (system).

Acceptance criteria
1. With a mocked LLM, the three scores and rationale are persisted and stage becomes `scored`.
2. Scores outside 0-100 or non-integers are rejected by the response schema.
3. On `NoTextError`/`LLMError`: `scoring_status='failed'`, `scoring_error` set, stage unchanged.
4. The prompt file contains the no-protected-attributes instruction (test asserts it is included in the call).
