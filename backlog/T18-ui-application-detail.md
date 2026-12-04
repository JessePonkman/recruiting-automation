# T18: Application detail page
Depends on: T17, T14

Shows the CV (presigned link or embedded PDF), the three scores with rationale and evidence quotes, pass/fail with the reasons (weighted score vs threshold, hard floor),
highlights (strengths, weaknesses, summary, interview questions with copy button), and the stage history from `stage_event`.
A "generate highlights" button for below-threshold candidates.

Acceptance criteria
1. Renders all sections from API data, with empty states for not-scored-yet and no-highlights.
2. Stage history shows who, when, and the reason.
3. Component tests for the pass and fail renderings.
