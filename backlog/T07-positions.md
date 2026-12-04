# T07: Position CRUD
Depends on: T03

Endpoints to create, list, get, update, close positions. `scoring_config` validated by a pydantic model:
weights for hard/soft/cultural (>=0, sum > 0, normalized on save), `hard_floor` 0-100, `threshold` 0-100.
Defaults: weights 0.5/0.2/0.3, hard_floor 50, threshold 65. `jd_text` is required and non-empty.

Acceptance criteria
1. Invalid config (negative weight, all-zero weights, threshold >100) returns 422.
2. Omitted config gets the defaults; stored weights sum to 1.
3. Closed positions reject new applications (enforced in T08, covered there).
4. Tests cover validation and CRUD.
