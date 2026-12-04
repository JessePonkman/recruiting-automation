# T12: Threshold engine
Depends on: T11

Pure function `evaluate(scores, config) -> (weighted_score, passed)` with `passed = weighted_score >= threshold AND score_hard >= hard_floor`.
If `score_cultural` is null, drop that weight and renormalize the others. Call it at the end of `score_application`: persist `weighted_score` and `passed`;
if not passed, set stage `below_threshold` (with a system `stage_event`), else leave `scored`.
Nothing is ever deleted; the override path is T08.

Acceptance criteria
1. Table-driven unit tests: exactly-at-threshold passes; high mean but hard below floor fails; null cultural renormalizes; weights 1/0/0 equals hard only.
2. Integration test: failing candidate ends in `below_threshold` with an event, passing one stays `scored`.
