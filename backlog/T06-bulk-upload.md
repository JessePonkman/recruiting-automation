# T06: Bulk CV upload
Depends on: T05

`POST /candidates/bulk` accepting several files (max 50). Reuse the T05 logic per file (extract it into a shared function, do not copy).
Response is per-file: `created` (id), `duplicate` (existing id) or `error` (reason). One bad file never fails the batch.

Acceptance criteria
1. A batch with 1 valid, 1 duplicate, 1 invalid file returns 200 with the three statuses in input order.
2. >50 files returns 413/422.
3. Tests cover the above.
