# T04: Blob storage adapter
Depends on: T01

A small module `storage.py` over boto3 with `put(key, bytes, content_type)`, `get(key)`, `presigned_url(key, ttl)`.
Configured only by env (`S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_REGION`), so the same code runs on MinIO and Cloudflare R2.
Create the bucket on startup if missing in dev only (flag).

Acceptance criteria
1. Integration test against the compose MinIO: put, get returns identical bytes, presigned URL downloads them.
2. Missing key raises a typed `NotFound` error.
3. No MinIO-specific code paths.
Out of scope: deletion policies, virus scanning.
