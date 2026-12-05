# T19: Free-tier deployment
Depends on: all

Dockerfile for backend (and worker as a second process using the same image), frontend as static build.
Deploy docs in `DEPLOY.md`: Neon (Postgres), Cloudflare R2 (blob), Cloudflare Pages (frontend), backend on Render free or Cloud Run.
GitHub Actions: lint + tests on PR. Migrations run on deploy. A smoke-test script hits /health, logs in, uploads a CV.

Acceptance criteria
1. `docker build` works for backend; the container starts against the compose services.
2. CI runs lint and tests on pull requests.
3. DEPLOY.md lists every env var and states the free-tier limits to re-verify (cold starts, storage caps).
Out of scope: actually provisioning accounts (done by a human).
Note: the R2 bucket needs a CORS rule allowing the frontend origin for the CV viewer's presigned-URL redirect.
