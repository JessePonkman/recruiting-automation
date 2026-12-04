# T16: Positions and candidates UI
Depends on: T15, T07, T05, T06

Positions list/create/edit (JD text, values profile, scoring config with sensible inputs and the defaults from T07).
Candidates list with search, upload form (single and multi-file) showing per-file results from the bulk endpoint, including duplicates linking to the existing candidate.

Acceptance criteria
1. Validation errors from the API are shown next to the fields.
2. Uploading 3 files with one duplicate shows 2 created and 1 duplicate with a link.
3. Component tests for the upload result rendering and the config form.
