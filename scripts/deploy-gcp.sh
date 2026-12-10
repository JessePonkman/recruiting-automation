#!/usr/bin/env bash
# deploy-gcp.sh – single repeatable deploy path for the recruiting app on GCP.
# Required env vars: GCP_PROJECT, GCP_REGION, GCS_BUCKET, AR_REPO
# Optional: SERVICE (default: recruiting), DRY_RUN=1 (print commands, do not execute)
set -euo pipefail

# --- Validate required inputs ------------------------------------------------
missing=()
for var in GCP_PROJECT GCP_REGION GCS_BUCKET AR_REPO; do
    if [[ -z "${!var:-}" ]]; then
        missing+=("${var}")
    fi
done
if [[ ${#missing[@]} -gt 0 ]]; then
    echo "Missing required variables: ${missing[*]}" >&2
    exit 2
fi

SERVICE="${SERVICE:-recruiting}"
IMAGE="${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT}/${AR_REPO}/${SERVICE}"

# --- Helper: print in DRY_RUN, execute otherwise ----------------------------
run() {
    if [[ "${DRY_RUN:-}" == "1" ]]; then
        echo "$*"
    else
        "$@"
    fi
}

# --- 1. Build and push the image ---------------------------------------------
run gcloud builds submit \
    --tag "${IMAGE}" \
    --project "${GCP_PROJECT}"

# --- 2. Create-or-update the migrate job and execute it ----------------------
run gcloud run jobs deploy "${SERVICE}-migrate" \
    --image "${IMAGE}" \
    --region "${GCP_REGION}" \
    --project "${GCP_PROJECT}" \
    --command "alembic" \
    --args "upgrade,head" \
    --set-secrets "DATABASE_URL=DATABASE_URL:latest"

run gcloud run jobs execute "${SERVICE}-migrate" \
    --region "${GCP_REGION}" \
    --project "${GCP_PROJECT}" \
    --wait

# --- 3. Deploy the Cloud Run service -----------------------------------------
run gcloud run deploy "${SERVICE}" \
    --image "${IMAGE}" \
    --region "${GCP_REGION}" \
    --project "${GCP_PROJECT}" \
    --platform managed \
    --allow-unauthenticated \
    --set-secrets "DATABASE_URL=DATABASE_URL:latest,JWT_SECRET=JWT_SECRET:latest,S3_ACCESS_KEY=S3_ACCESS_KEY:latest,S3_SECRET_KEY=S3_SECRET_KEY:latest,GOOGLE_API_KEY=GOOGLE_API_KEY:latest" \
    --set-env-vars "S3_ENDPOINT_URL=https://storage.googleapis.com,S3_REGION=auto,S3_BUCKET=${GCS_BUCKET},AWS_REQUEST_CHECKSUM_CALCULATION=when_required"
