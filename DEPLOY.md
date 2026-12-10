# Deploying the Recruiting App to GCP

The app runs as a single Cloud Run service in **us-central1**. The built SPA is
served from the same container as the API. CVs are stored in Cloud Storage via
its S3-compatible API. Secrets live in Secret Manager. The database is **Neon**
(Postgres, outside GCP). No staging environment exists; deployments go straight
to production after merge.

> **Live steps run only after merge.** A human must confirm each mutating
> `gcloud` or Neon command before running it.

---

## One-time setup (human steps)

### GCP project

1. Create a new GCP project and link billing to it.
2. Enable these APIs:
   ```
   gcloud services enable run.googleapis.com \
       artifactregistry.googleapis.com \
       cloudbuild.googleapis.com \
       secretmanager.googleapis.com
   ```
3. Create an Artifact Registry Docker repository:
   ```
   gcloud artifacts repositories create recruiting \
       --repository-format=docker \
       --location=us-central1
   ```
4. Create a GCS bucket in us-central1:
   ```
   gcloud storage buckets create gs://<BUCKET_NAME> \
       --location=us-central1
   ```
5. Create a service account, grant it access to the bucket, and create an HMAC key for S3-compatible access:
   ```
   gcloud iam service-accounts create recruiting-storage \
       --display-name="Recruiting Storage SA"
   gcloud storage buckets add-iam-policy-binding gs://<BUCKET_NAME> \
       --member=serviceAccount:recruiting-storage@<PROJECT>.iam.gserviceaccount.com \
       --role=roles/storage.objectUser
   gcloud storage hmac create recruiting-storage@<PROJECT>.iam.gserviceaccount.com
   ```
   Save the HMAC access key and secret as `S3_ACCESS_KEY` and `S3_SECRET_KEY`.
6. Add a bucket CORS rule allowing `GET` from the service's `run.app` origin
   (needed for the CV viewer's presigned redirect). The exact origin is only
   known after the first deploy. Example `cors.json`:
   ```json
   [{"origin":["https://<SERVICE>-<HASH>-uc.a.run.app"],"method":["GET"],"responseHeader":["*"],"maxAgeSeconds":3600}]
   ```
   Apply with:
   ```
   gcloud storage buckets update gs://<BUCKET_NAME> --cors-file=cors.json
   ```

### Neon database

1. Create a Neon project, database, and role.
2. Use the **direct** (non-pooled) connection string with `sslmode=require`.
   The pooled PgBouncer endpoint can break Alembic and psycopg3 prepared
   statements; do not use it.
3. Example URL format:
   ```
   postgresql://<ROLE>:<PASSWORD>@<HOST>.neon.tech/<DATABASE>?sslmode=require
   ```

### Secret Manager

Create these five secrets and grant the Cloud Run runtime service account
`roles/secretmanager.secretAccessor` on each:

| Secret name        | Description                                      |
|--------------------|--------------------------------------------------|
| `DATABASE_URL`     | Neon direct connection string with sslmode=require |
| `JWT_SECRET`       | Strong random secret for JWT signing             |
| `S3_ACCESS_KEY`    | GCS HMAC access key ID                           |
| `S3_SECRET_KEY`    | GCS HMAC secret                                  |
| `GOOGLE_API_KEY`   | Gemini API key (use a dedicated prod key)        |

Create each secret by piping the value directly (avoids a trailing newline being stored):
```
printf '%s' "$DATABASE_URL_VALUE"  | gcloud secrets create DATABASE_URL  --data-file=-
printf '%s' "$JWT_SECRET_VALUE"    | gcloud secrets create JWT_SECRET    --data-file=-
printf '%s' "$S3_ACCESS_KEY_VALUE" | gcloud secrets create S3_ACCESS_KEY --data-file=-
printf '%s' "$S3_SECRET_KEY_VALUE" | gcloud secrets create S3_SECRET_KEY --data-file=-
printf '%s' "$GOOGLE_API_KEY_VALUE"| gcloud secrets create GOOGLE_API_KEY --data-file=-
```

---

## First deploy

```
GCP_PROJECT=<project> \
GCP_REGION=us-central1 \
GCS_BUCKET=<bucket> \
AR_REPO=recruiting \
scripts/deploy-gcp.sh
```

This runs `gcloud builds submit`, the migrate job, and `gcloud run deploy` in
order. See `scripts/deploy-gcp.sh` for the full logic.

### Create the first HR user

`gcloud run jobs execute` cannot override the container command interactively and
Cloud Run jobs have no stdin, so `python -m app.cli create_user` would receive an
empty password and exit 1. Create the user locally instead:

```
gcloud auth configure-docker us-central1-docker.pkg.dev
(
  export DATABASE_URL="$(gcloud secrets versions access latest --secret=DATABASE_URL --project=<PROJECT>)"
  docker run --rm -it -e DATABASE_URL \
    us-central1-docker.pkg.dev/<PROJECT>/recruiting/recruiting \
    python -m app.cli create_user <EMAIL>
)
```

The human types the password at the interactive prompt.

### Smoke test

```
SMOKE_PASSWORD=<password> scripts/smoke.sh https://<SERVICE>.run.app <EMAIL>
```

The script checks `/health`, then `/auth/login`, then `GET /api/positions`.
See `scripts/smoke.sh` for details.

---

## Re-deploy (rolling update)

Run the same `scripts/deploy-gcp.sh` command shown in [First deploy](#first-deploy),
then re-run `scripts/smoke.sh`.

### Rollback

```
gcloud run services update-traffic recruiting \
    --region=us-central1 \
    --to-revisions=<PREV_REVISION>=100
```

---

## Environment variables

All variables are read by the app at startup. Secrets are injected from Secret
Manager by Cloud Run; the remaining plain vars are set in `--set-env-vars`.

| Variable                    | Secret? | Prod value / notes                                      |
|-----------------------------|---------|--------------------------------------------------------|
| `DATABASE_URL`              | ✓       | Neon direct URL with `sslmode=require`                 |
| `JWT_SECRET`                | ✓       | Strong random string; rotate if leaked                 |
| `S3_ACCESS_KEY`             | ✓       | GCS HMAC access key ID                                 |
| `S3_SECRET_KEY`             | ✓       | GCS HMAC secret                                        |
| `GOOGLE_API_KEY`            | ✓       | Gemini API key                                         |
| `S3_ENDPOINT_URL`           |         | `https://storage.googleapis.com`                       |
| `S3_REGION`                 |         | `auto`                                                 |
| `S3_BUCKET`                 |         | GCS bucket name                                        |
| `S3_CREATE_BUCKET`          |         | `false` in prod (bucket is pre-created)                |
| `AWS_REQUEST_CHECKSUM_CALCULATION` |  | `when_required` (boto3 GCS compatibility)             |
| `ANTHROPIC_API_KEY`         |         | Leave blank; not used in prod                          |
| `LLM_MODEL`                 |         | Defaults to `google_genai:gemini-flash-lite-latest`    |
| `CLOUDFLARE_ACCOUNT_ID`     |         | Leave blank; banner gen not used in v1                 |
| `CLOUDFLARE_API_TOKEN`      |         | Leave blank; banner gen not used in v1                 |
| `BANNER_MODEL`              |         | Defaults to CF Flux model; unused in v1                |
| `JWT_EXPIRE_MINUTES`        |         | Defaults to 60                                         |
| `CORS_ORIGINS`              |         | Leave default; SPA is same-origin in prod              |
| `IMAP_HOST`                 |         | Leave blank; email ingestion not used in prod          |
| `IMAP_USER`                 |         | Leave blank                                            |
| `IMAP_PASSWORD`             |         | Leave blank                                            |
| `IMAP_FOLDER`               |         | Leave default (`INBOX`)                                |
| `FRONTEND_DIST`             |         | Set to `/app/frontend/dist` in Dockerfile              |
| `HIRING_ROOM_BASE_URL`      |         | Leave blank; Hiring Room is not used in this deploy   |
| `HIRING_ROOM_CLIENT_ID`     |         | Leave blank                                            |
| `HIRING_ROOM_CLIENT_SECRET` |         | Leave blank                                            |
| `HIRING_ROOM_USERNAME`      |         | Leave blank                                            |
| `HIRING_ROOM_PASSWORD`      |         | Leave blank                                            |
| `HIRING_ROOM_VACANCY_POSITIONS` |     | Leave blank                                            |

---

## Scoring (T20 prerequisite)

Prod scoring must **not** be relied on until **T20** is merged.

Under Cloud Run's default request-based CPU throttling, the
`BackgroundTask` that scores an application after upload can be
interrupted mid-run. If that happens, the application row stays in
`running` state and `POST /api/applications/{id}/rescore` refuses it
with 409.

After T20 is merged, add a Cloud Run worker job and Cloud Scheduler
trigger with these commands (do not run them now):

```
# Worker job (T20)
gcloud run jobs create recruiting-worker ...

# Scheduler (T20)
gcloud scheduler jobs create http recruiting-score-worker ...
```

---

## Free-tier limits to re-verify

- **Neon**: free-tier storage cap, monthly compute-hour quota, and
  auto-suspend cold-start latency (adds to Cloud Run cold starts).
- **Cloud Run**: free-tier request and CPU-second quotas.
- **GCS**: free-tier egress and operation quotas.
