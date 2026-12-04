# T05: Candidate creation with CV upload
Depends on: T03, T04

`POST /candidates` (multipart: `cv` file PDF or DOCX, max 10 MB, plus optional `full_name`, `email`, `phone`, `linkedin_url`).
Store the file via the storage adapter, compute sha256, and set `cv_blob_key`, `cv_sha256`, `cv_kind='raw'`, `cv_uploaded_at` on the candidate row.
Normalize email (lowercase, trim) and linkedin_url (strip query and trailing slash).
Dedupe: if sha256, email or linkedin_url matches an existing candidate, return 409 with the existing candidate id (do not create).
Also `GET /candidates/{id}`, `GET /candidates` (paginated, search by name/email), `GET /candidates/{id}/cv` (redirect to a presigned URL).

Acceptance criteria
1. Valid PDF/DOCX creates a candidate and the blob exists at `cv_blob_key`.
2. Wrong type (checked by content, not only extension), empty file, or >10 MB returns 4xx.
3. Re-uploading the same file, or a new file with an already-used email/linkedin, returns 409 with the existing id.
4. Endpoints require auth. Tests cover each case.
Out of scope: merge tool, CV parsing, normalized CV.
