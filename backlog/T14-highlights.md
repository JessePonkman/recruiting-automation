# T14: Candidate highlights
Depends on: T12

For applications with `passed = true` (run right after scoring in the worker), call the LLM once and store in `application.highlights`:
`strengths` (3-5, each tied to a JD requirement), `weaknesses` (2-4, honest gaps vs the JD), `summary` (<=120 words), `questions` (5-8 soft-skill questions for a first interview, tied to the candidate's CV).
Not generated for `below_threshold`; generated on demand via `POST /applications/{id}/highlights` for HR overrides.
Same rule as T11: no protected attributes. Schema-validated.

Acceptance criteria
1. Mocked LLM: passers get highlights, non-passers do not.
2. On-demand endpoint works for a `below_threshold` application and is auth-protected.
3. Schema enforces the counts and the word limit.
