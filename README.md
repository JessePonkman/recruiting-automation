# Recruiting

Recruiting is a web app recruiters use to take in CVs, score each candidate against a position's job description on hard skills, soft skills, and cultural fit, and move applications through a hiring pipeline.

## Proceso

```mermaid
flowchart TD
  ingreso[Ingreso] --> nueva[Nueva]
  nueva --> requisitos[Requisitos excluyentes]
  requisitos --> puntaje[Puntaje]
  puntaje --> umbral{"¿Supera el umbral?"}
  umbral -->|Sí| puntuada[Puntuada]
  puntuada --> destacados[Aspectos destacados]
  destacados --> preseleccionada[Preseleccionada]
  preseleccionada --> entrevista[Entrevista]
  entrevista --> oferta[Oferta]
  oferta --> contratada[Contratada]
  umbral -->|No| bajo[Bajo el umbral]
```

Ingreso is a manual upload, mail, or Hiring Room. Requisitos excluyentes run before the score. Clearing the bar lands on Puntuada, with aspectos destacados, and you move the person on to Contratada. Missing the bar lands on Bajo el umbral.

## Prerequisites

From the repo root, Docker Compose is required. Python 3.11 or newer, and Node.js ^20.19.0 or >=22.12.0 (Vite's engines). @testing-library/jest-dom in the frontend lockfile declares node >=22.

`docker compose up -d --wait` starts Postgres 16 on port 5432 and MinIO on 9000, console 9001.

The compose defaults and backend/.env.example already match. Copy that file; do not paste its values here.

## Backend

From `backend/`:

`pip install -e ".[dev]"`

Copy `.env.example` to `.env`. `.env` is gitignored and must not be committed.

`python -m alembic upgrade head`

There is no self-signup. `python -m app.cli create_user <email>` prompts twice. An empty password or a mismatch creates nobody and exits non-zero. The email is stored lowercased.

`python -m uvicorn app.main:app --reload` serves the API on port 8000. `GET /health` returns 200 `{"status":"ok"}`. FastAPI's generated docs are at `/docs`. Login is `POST /auth/login` and fails until JWT_SECRET is non-empty, because an empty secret refuses to issue or verify tokens. Sessions last JWT_EXPIRE_MINUTES, default 60. A 401 clears the browser token and returns the user to /login.

## Frontend

From `frontend/`, `npm ci` (`package-lock.json` is committed) and `npm run dev`. Vite serves the UI at http://localhost:5173. The API base is VITE_API_URL, default http://localhost:8000. CORS_ORIGINS defaults to that Vite origin; a different UI port must be added to CORS_ORIGINS.

## Settings

Required to log in: JWT_SECRET (non-empty). Required to score with the default model: GOOGLE_API_KEY and LLM_MODEL=google_genai:gemini-flash-lite-latest. LLM_MODEL must be provider:model; the only providers are google_genai (GOOGLE_API_KEY) and anthropic (ANTHROPIC_API_KEY). A bare model id is rejected.

S3_CREATE_BUCKET=true in the example makes startup create the bucket; the code default is false. DATABASE_URL and the other S3 settings stay as the local defaults in backend/.env.example.

Banners need CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN (BANNER_MODEL default @cf/black-forest-labs/flux-2-klein-4b).

Mail needs IMAP_HOST, IMAP_USER, and IMAP_PASSWORD. IMAP_FOLDER default INBOX.

Hiring Room uses HIRING_ROOM_BASE_URL, HIRING_ROOM_CLIENT_ID, HIRING_ROOM_CLIENT_SECRET, HIRING_ROOM_USERNAME, HIRING_ROOM_PASSWORD, and HIRING_ROOM_VACANCY_POSITIONS.

## Processes

`python -m app.worker` scores pending applications still in New, sleeping --every seconds when idle (default 5); `--once` drains and exits. Adding an application also schedules that same drain inside the API process. `POST /api/applications/{id}/rescore` only sets scoring back to pending when the stage is still New and status is failed or done; it does not drain, and there is no Rescore button.

`python -m app.email_ingest` polls unread mail (--once, or --every default 60) and exits 2 when IMAP_HOST, IMAP_USER, or IMAP_PASSWORD is missing. It stores PDF and DOCX attachments (other mail stays unread), marks the message read once a CV is stored or already known, and opens source=email applications only for open positions whose title equals the subject (case-insensitive, whitespace collapsed).

`python -m app.hiring_room` (--once, or --every default 60) exits 2 when any of the five credential settings is missing. HIRING_ROOM_VACANCY_POSITIONS is comma-separated vacancyId:positionId. An empty mapping, an unknown vacancy, or a closed position stores the candidate and opens no application; a mapped open position opens source=job_posting. Sources, Run now, calls one --once poll of mail or hiring-room inside the API.

## Using the app

Unauthenticated visitors are sent to /login. After login the app lands on /positions. The header brand is Recruiting; the nav is Positions, Candidates, and Sources, plus Log out.

New position asks for Title, Job description, Values profile, Hard/Soft/Cultural weight (defaults 0.5, 0.2, 0.3, scaled so they sum to 1), Hard floor (default 50), and Threshold (default 65). New positions are open. The list links the title to the position page and offers Edit and Pipeline. The position page shows the description, values, scoring numbers, and a Banner button. There is no control in the UI to close a position; POST /api/positions/{id}/close sets status closed, and a closed position rejects new applications.

Candidates: upload one or many CVs (PDF or DOCX only, max 10 MB each, max 50 files). The form reports created, duplicate, or error. A duplicate is the same file hash, email, or LinkedIn URL. A manual upload does not ask for a name, so the row stays unnamed until edited. Search matches name or email. The candidate page can edit Name, Email, Phone, and LinkedIn, shows Open CV, and Delete candidate confirms and deletes that person and all of their applications. Saving a duplicate email or LinkedIn points at the existing candidate.

## Pipeline

The main path is drawn in [Proceso](#proceso). The board has nine stages in order: New, Needs review, Scored, Below threshold, Shortlisted, Interview, Offer, Hired, Rejected. Add candidate picks an existing candidate (first page only, up to 100, no search in the dialog) and a source: LinkedIn, Job posting, Email, Manual, or Referral. Referral requires a referrer; any other source must not send one. Cards show source and scoring status (pending, running, done, failed) and link to the application. The board refetches about every 3 seconds while any card is pending or running. Legal moves: Scored to Shortlisted to Interview to Offer to Hired; Rejected from any stage that is not already Rejected; Below threshold to Shortlisted only, with a reason; Needs review to New only, with a reason, which queues scoring again. Any other move is refused and the card stays put. Remove confirms and takes the candidate off that position only; it is refused while scoring is running. Scoring runs triage against must-haves in the job description first: missing must-haves go to Rejected, unclear ones to Needs review, and a pass continues to scores. Scores are 0-100 for hard, soft, and cultural; a blank values profile leaves cultural unset. Passed means weighted score >= threshold and hard >= hard floor. Failing that moves the application to Below threshold and does not delete it. Passers get highlights automatically. The application page shows the CV, triage (or Not triaged yet), pass/fail against the threshold and hard floor, scores with evidence and gaps, highlights (summary, strengths, weaknesses, interview questions that can be copied), and stage history. Generate highlights is shown only while the stage is Below threshold. A failed score stays on the application and shows the error. Sources: Manual points at Candidates; Mail and Hiring Room have Run now and, when unconfigured, show that mail or Hiring Room is not configured on the server; LinkedIn has no integration, and Easy Apply mail with a CV attached is picked up by Mail. Banner, on the position page, previews and downloads banner-position-<id>.png. It is not stored, and job-description edits in that dialog are not saved. It accepts at most 4 PNG, JPEG, or WebP images (Style references and Images that must appear), and each file is capped at 10 MB.

## Checks

From backend/: `python -m pytest -q`, `python -m ruff check .`, and `python -m ruff format`. From frontend/: `npm test -- --run` and `npx tsc --noEmit`. `npm run build` is the frontend production build (tsc plus vite build) and is not a deploy. Tests must not call the real Anthropic, Gemini, or IMAP APIs. Tests that need Postgres or MinIO create a uniquely named database and bucket and drop them afterward; they must not use a fixed database name or ports other than the compose ports.

## Deploy

This branch does not deploy: there is no Dockerfile, no GitHub Actions workflow, no deploy script, and staging and production are not set up. Local blobs are MinIO through the S3 settings.
