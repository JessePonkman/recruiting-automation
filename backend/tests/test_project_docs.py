"""What a new person can learn from the project guide.

Reads only README.md, backend/README.md, backend/.env.example, and PRODUCT.md.
Does not import the app, start a server, or open a database.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DISPLAY_STAGES = [
    "New",
    "Needs review",
    "Scored",
    "Below threshold",
    "Shortlisted",
    "Interview",
    "Offer",
    "Hired",
    "Rejected",
]
STORED_STAGES = [
    "new",
    "needs_review",
    "scored",
    "below_threshold",
    "shortlisted",
    "interview",
    "offer",
    "hired",
    "rejected",
]
CANDIDATES_SENTENCE = (
    "Candidates arrive by LinkedIn, job posting, email, manual upload or referral."
)
OPERATING_HEADING = "## Operating Context\n"
CAPABILITIES_HEADING = "## Capabilities and Constraints\n"
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# Everything in PRODUCT.md except the Operating Context stage sentence.
# That sentence is the only PRODUCT.md change this task allows.
PRODUCT_BEFORE = """# Product

<!-- impeccable:product-schema 1 -->

Facts come from `backlog/README.md` and the code. No one could be interviewed, so everything marked (inferred) is an assumption, not a confirmed answer.

## Platform

web

## Users
HR recruiters who screen candidates against open positions and move them through a hiring pipeline. (inferred: a small internal team, desktop first, used all day, comfortable with tables and forms.)

## Product Purpose
Ingest CVs, score each candidate against a position's job description on three planes (hard skills, soft skills, cultural fit), flag those below a threshold without deleting them, and write highlights for those who pass. Success: a recruiter reaches a decision on each candidate quickly and can see why.

## Positioning
Scoring against the JD and the company values profile, with a logged HR override when a candidate falls below the threshold.

## Operating Context
"""
PRODUCT_AFTER = """## Capabilities and Constraints
Routes: login, positions (list, form, pipeline board), candidates (list, detail), application detail. Stack: Vite, React, TypeScript, no UI library, no web fonts. Product name in the header: "Recruiting" (inferred from the page title).

## Brand Commitments
None confirmed. No logo or brand colors exist (inferred: none wanted; a light, restrained look with one accent was the approved default).

## Evidence on Hand
No testimonials, metrics or brand assets. None may be invented.

## Product Principles
- Calm and scannable: recruiters read many rows a day.
- Never hide why a candidate was scored or moved.
- Copy and behavior stay as they are; styling does not rename things.

## Accessibility & Inclusion
WCAG AA contrast, visible keyboard focus, usable at 390px wide. (inferred standard)
"""

EMPTY_SETTINGS = (
    "GOOGLE_API_KEY",
    "ANTHROPIC_API_KEY",
    "JWT_SECRET",
    "CLOUDFLARE_ACCOUNT_ID",
    "CLOUDFLARE_API_TOKEN",
    "IMAP_HOST",
    "IMAP_USER",
    "IMAP_PASSWORD",
    "HIRING_ROOM_BASE_URL",
    "HIRING_ROOM_CLIENT_ID",
    "HIRING_ROOM_CLIENT_SECRET",
    "HIRING_ROOM_USERNAME",
    "HIRING_ROOM_PASSWORD",
)
LOCAL_DEFAULTS = {
    "DATABASE_URL": "postgresql://recruiting:recruiting@localhost:5432/recruiting",
    "S3_ENDPOINT_URL": "http://localhost:9000",
    "S3_ACCESS_KEY": "minioadmin",
    "S3_SECRET_KEY": "minioadmin",
    "S3_BUCKET": "recruiting",
    "S3_REGION": "us-east-1",
    "S3_CREATE_BUCKET": "true",
    "LLM_MODEL": "google_genai:gemini-flash-lite-latest",
    "BANNER_MODEL": "@cf/black-forest-labs/flux-2-klein-4b",
    "CORS_ORIGINS": '["http://localhost:5173"]',
}
FORBIDDEN_HOSTS = (
    "Cloud Run",
    "Neon",
    "Render",
    "Cloudflare Pages",
    "Secret Manager",
    "gemini-4-hydrogen",
)


def load(relative: str) -> tuple[str, list[str]]:
    path = ROOT / relative
    if not path.is_file():
        return "", [f"{relative} does not exist"]
    return path.read_text(encoding="utf-8"), []


def need(text: str, snippet: str, problems: list[str], message: str) -> None:
    if snippet not in text:
        problems.append(message)


def need_re(text: str, pattern: str, problems: list[str], message: str) -> None:
    if re.search(pattern, text, re.DOTALL) is None:
        problems.append(message)


def forbid(text: str, snippet: str, problems: list[str], message: str) -> None:
    if snippet in text:
        problems.append(message)


def forbid_re(text: str, pattern: str, problems: list[str], message: str) -> None:
    if re.search(pattern, text) is not None:
        problems.append(message)


def finish(problems: list[str]) -> None:
    assert not problems, "missing documentation behavior:\n- " + "\n- ".join(problems)


def opening(text: str) -> tuple[str, str]:
    """Title and the paragraph that follows it, before the next heading."""
    lines = text.splitlines()
    index = 0
    while index < len(lines) and not lines[index].strip():
        index += 1
    if index >= len(lines):
        return "", ""
    title_line = lines[index].strip()
    if not title_line.startswith("# ") or title_line.startswith("##"):
        return "", ""
    index += 1
    while index < len(lines) and not lines[index].strip():
        index += 1
    paragraph: list[str] = []
    while (
        index < len(lines) and lines[index].strip() and not lines[index].startswith("#")
    ):
        paragraph.append(lines[index].strip())
        index += 1
    return title_line[2:].strip(), " ".join(paragraph)


def mentions_near(
    text: str, anchor: str, pattern: str, before: int = 350, after: int = 450
) -> bool:
    for match in re.finditer(re.escape(anchor), text):
        start = max(0, match.start() - before)
        end = min(len(text), match.end() + after)
        if re.search(pattern, text[start:end]) is not None:
            return True
    return False


def in_order(text: str, names: list[str]) -> bool:
    position = 0
    for name in names:
        found = text.find(name, position)
        if found < 0:
            return False
        position = found + len(name)
    return True


def ordered_span(text: str, names: list[str], span: int = 500) -> bool:
    start = 0
    while True:
        found = text.find(names[0], start)
        if found < 0:
            return False
        if in_order(text[found : found + span], names):
            return True
        start = found + len(names[0])


def stage_order_problem(text: str, names: list[str], label: str) -> str | None:
    if ordered_span(text, names):
        return None
    missing = [name for name in names if name not in text]
    if missing:
        return f"{label} is missing: {', '.join(missing)}"
    return f"{label} are not in board order: {', '.join(names)}"


def parse_env(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().split(" #", 1)[0].strip()
    return values


def forbid_hosts(text: str, problems: list[str], where: str) -> None:
    for host in FORBIDDEN_HOSTS:
        pattern = r"\b" + re.escape(host) + r"\b"
        forbid_re(text, pattern, problems, f"{where} must not mention {host}")


def test_root_readme_opens_with_what_recruiting_is():
    text, problems = load("README.md")
    title, paragraph = opening(text)
    if not title:
        problems.append("README.md must open with a title")
    if not paragraph:
        problems.append(
            "the paragraph after the title must say what Recruiting is, in 80 words or fewer"
        )
    elif len(paragraph.split()) > 80:
        problems.append(
            f"the opening paragraph is {len(paragraph.split())} words; keep it to 80 or fewer"
        )
    facts = (
        (r"web app(?:lication)?", "it is a web app"),
        (r"recruiter", "recruiters use it"),
        (r"\bCVs?\b", "they take in CVs"),
        (r"scor", "they score candidates"),
        (r"job description", "scoring is against a position's job description"),
        (r"hard skills", "hard skills are one of the three scores"),
        (r"soft skills", "soft skills are one of the three scores"),
        (r"cultural fit", "cultural fit is one of the three scores"),
        (r"pipeline", "applications move through a hiring pipeline"),
        (r"Recruiting", "the in-app name is Recruiting"),
    )
    for pattern, message in facts:
        flags = 0 if pattern == "Recruiting" else re.IGNORECASE
        if re.search(pattern, paragraph, flags) is None:
            problems.append(f"opening paragraph must tell a new person that {message}")
    forbid_re(
        paragraph,
        r"Cloud Run|\bNeon\b|\bRender\b",
        problems,
        "opening paragraph must not mention Cloud Run, Neon, or Render",
    )
    forbid_re(
        paragraph,
        r"secret|deploy",
        problems,
        "opening paragraph must not mention secrets or an unmerged deploy",
    )
    forbid_re(
        paragraph,
        EMAIL.pattern,
        problems,
        "opening paragraph must not contain an email address",
    )
    finish(problems)


def test_root_readme_states_local_prerequisites():
    text, problems = load("README.md")
    need(
        text,
        "docker compose up -d --wait",
        problems,
        "from the repo root the reader runs docker compose up -d --wait",
    )
    need_re(
        text,
        r"repo(?:sitory)? root",
        problems,
        "docker compose is run from the repo root",
    )
    need_re(
        text,
        r"Python 3\.11|3\.11 or newer",
        problems,
        "backend requires Python 3.11 or newer",
    )
    need(
        text, "20.19.0", problems, "Node.js may be ^20.19.0, as Vite's engines declare"
    )
    need(
        text, "22.12.0", problems, "Node.js may be >=22.12.0, as Vite's engines declare"
    )
    need(
        text,
        "@testing-library/jest-dom",
        problems,
        "jest-dom in the frontend lockfile declares a newer Node",
    )
    need_re(
        text,
        r"node >=\s*22|Node\.?js >=\s*22|>=22",
        problems,
        "jest-dom declares node >=22",
    )
    need_re(
        text, r"Docker Compose|docker compose", problems, "Docker Compose is required"
    )
    need_re(text, r"[Pp]ostgre(?:s|SQL) 16", problems, "compose starts Postgres 16")
    need_re(text, r"\b5432\b", problems, "Postgres is on port 5432")
    need(text, "MinIO", problems, "compose starts MinIO")
    need_re(text, r"\b9000\b", problems, "MinIO is on port 9000")
    need_re(text, r"\b9001\b", problems, "the MinIO console is on port 9001")
    need(
        text,
        ".env.example",
        problems,
        "point at backend/.env.example instead of copying its values",
    )
    need_re(
        text,
        r"\.env\.example.{0,160}match|match.{0,160}\.env\.example",
        problems,
        "compose defaults and backend/.env.example already match",
    )
    forbid(text, "minioadmin", problems, "the README must not copy the MinIO password")
    forbid(
        text,
        "recruiting:recruiting",
        problems,
        "the README must not copy the database password",
    )
    finish(problems)


def test_root_readme_backend_setup_matches_real_commands():
    text, problems = load("README.md")
    need_re(
        text,
        r"pip install -e [\"']\.\[dev\][\"']",
        problems,
        'backend setup is pip install -e ".[dev]"',
    )
    need(text, ".env.example", problems, "the reader copies .env.example to .env")
    need_re(
        text,
        r"\.env(?!\.example)",
        problems,
        "the copy destination is .env, not only .env.example",
    )
    need_re(
        text,
        r"gitignore|must not be committed|do not commit",
        problems,
        ".env is gitignored and must not be committed",
    )
    need(
        text,
        "python -m alembic upgrade head",
        problems,
        "migrations run with python -m alembic upgrade head",
    )
    need(
        text,
        "python -m app.cli create_user",
        problems,
        "the first user is python -m app.cli create_user <email>",
    )
    need_re(
        text,
        r"(no|without).{0,40}self-?signup|self-?signup.{0,40}(no|not)",
        problems,
        "there is no self-signup",
    )
    need_re(text, r"twice", problems, "create_user prompts for the password twice")
    need_re(text, r"empty password", problems, "an empty password creates nobody")
    need_re(text, r"mismatch", problems, "a password mismatch creates nobody")
    need_re(text, r"non-?zero", problems, "a bad password exits non-zero")
    need_re(text, r"lowercas", problems, "the email is stored lowercased")
    need(
        text,
        "python -m uvicorn app.main:app --reload",
        problems,
        "the API is served with python -m uvicorn app.main:app --reload",
    )
    need_re(text, r"\b8000\b", problems, "the API listens on port 8000")
    need_re(
        text,
        r"/health.{0,80}\b200\b|\b200\b.{0,40}/health",
        problems,
        "GET /health returns 200",
    )
    need_re(
        text, r'\{"status":\s*"ok"\}', problems, 'GET /health returns {"status":"ok"}'
    )
    need(text, "/docs", problems, "FastAPI's generated docs are at /docs")
    need(text, "/auth/login", problems, "login is POST /auth/login")
    need(text, "JWT_SECRET", problems, "login fails until JWT_SECRET is non-empty")
    need_re(
        text,
        r"JWT_SECRET.{0,120}(empty|refus)|refus.{0,120}JWT_SECRET",
        problems,
        "an empty JWT_SECRET refuses to issue or verify tokens",
    )
    need(text, "JWT_EXPIRE_MINUTES", problems, "sessions last JWT_EXPIRE_MINUTES")
    need_re(
        text,
        r"JWT_EXPIRE_MINUTES.{0,40}\b60\b|\b60\b.{0,40}JWT_EXPIRE_MINUTES",
        problems,
        "JWT_EXPIRE_MINUTES defaults to 60",
    )
    need_re(text, r"\b401\b", problems, "a 401 clears the browser token")
    need(text, "/login", problems, "a 401 returns the user to /login")
    finish(problems)


def test_root_readme_frontend_setup_matches_real_commands():
    text, problems = load("README.md")
    need_re(text, r"frontend/", problems, "frontend setup is run from frontend/")
    need(text, "npm ci", problems, "frontend dependencies are installed with npm ci")
    need(
        text,
        "package-lock.json",
        problems,
        "package-lock.json is committed, so the reader uses npm ci",
    )
    need(text, "npm run dev", problems, "the UI is started with npm run dev")
    need(
        text,
        "http://localhost:5173",
        problems,
        "Vite serves the UI at http://localhost:5173",
    )
    need(text, "VITE_API_URL", problems, "the API base is VITE_API_URL")
    need(
        text,
        "http://localhost:8000",
        problems,
        "VITE_API_URL defaults to http://localhost:8000",
    )
    need(text, "CORS_ORIGINS", problems, "CORS_ORIGINS defaults to the Vite origin")
    need_re(
        text,
        r"CORS_ORIGINS.{0,160}(different|another|other).{0,30}port|(different|another|other).{0,30}port.{0,160}CORS_ORIGINS",
        problems,
        "a different UI port must be added to CORS_ORIGINS",
    )
    forbid(
        text,
        "npm run lint",
        problems,
        "package.json has no lint script, so the README must not document npm run lint",
    )
    finish(problems)


def test_root_readme_lists_local_settings():
    text, problems = load("README.md")
    need(text, "JWT_SECRET", problems, "login requires a non-empty JWT_SECRET")
    need_re(
        text,
        r"JWT_SECRET.{0,80}non-empty|non-empty.{0,40}JWT_SECRET",
        problems,
        "JWT_SECRET must be non-empty",
    )
    need(
        text,
        "GOOGLE_API_KEY",
        problems,
        "scoring with the default model needs GOOGLE_API_KEY",
    )
    need(
        text,
        "google_genai:gemini-flash-lite-latest",
        problems,
        "the default model is google_genai:gemini-flash-lite-latest",
    )
    need(text, "provider:model", problems, "LLM_MODEL must be provider:model")
    need(
        text,
        "google_genai",
        problems,
        "google_genai is a provider and uses GOOGLE_API_KEY",
    )
    need(
        text,
        "anthropic",
        problems,
        "anthropic is a provider and uses ANTHROPIC_API_KEY",
    )
    need(
        text,
        "ANTHROPIC_API_KEY",
        problems,
        "the anthropic provider needs ANTHROPIC_API_KEY",
    )
    need_re(
        text,
        r"bare.{0,60}reject|reject.{0,60}bare",
        problems,
        "a bare model id is rejected",
    )
    need(
        text,
        "S3_CREATE_BUCKET",
        problems,
        "the example sets S3_CREATE_BUCKET=true while the code default is false",
    )
    need_re(
        text,
        r"S3_CREATE_BUCKET.{0,80}true.{0,80}false|S3_CREATE_BUCKET=true",
        problems,
        "S3_CREATE_BUCKET=true in the example makes startup create the bucket",
    )
    need_re(
        text,
        r"default(?:s to)? false|code default is false",
        problems,
        "the code default for S3_CREATE_BUCKET is false",
    )
    need(text, "DATABASE_URL", problems, "DATABASE_URL stays at the local default")
    need(text, "CLOUDFLARE_ACCOUNT_ID", problems, "banners need CLOUDFLARE_ACCOUNT_ID")
    need(text, "CLOUDFLARE_API_TOKEN", problems, "banners need CLOUDFLARE_API_TOKEN")
    need(
        text,
        "@cf/black-forest-labs/flux-2-klein-4b",
        problems,
        "BANNER_MODEL defaults to @cf/black-forest-labs/flux-2-klein-4b",
    )
    for name in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD", "IMAP_FOLDER"):
        need(text, name, problems, f"mail settings include {name}")
    need(text, "INBOX", problems, "IMAP_FOLDER defaults to INBOX")
    for name in (
        "HIRING_ROOM_BASE_URL",
        "HIRING_ROOM_CLIENT_ID",
        "HIRING_ROOM_CLIENT_SECRET",
        "HIRING_ROOM_USERNAME",
        "HIRING_ROOM_PASSWORD",
        "HIRING_ROOM_VACANCY_POSITIONS",
    ):
        need(text, name, problems, f"Hiring Room settings include {name}")
    forbid(
        text,
        "gemini-4-hydrogen",
        problems,
        "do not name gemini-4-hydrogen; it is not the default model",
    )
    forbid_re(
        text, EMAIL.pattern, problems, "the README must not contain an email address"
    )
    finish(problems)


def test_env_example_has_empty_secrets_and_imap():
    text, problems = load("backend/.env.example")
    values = parse_env(text)
    for key in EMPTY_SETTINGS:
        if key not in values:
            problems.append(f"{key} must be present and empty")
        elif values[key] != "":
            problems.append(f"{key} must be empty, not {values[key]!r}")
    if values.get("IMAP_FOLDER") != "INBOX":
        problems.append(f"IMAP_FOLDER must be INBOX, not {values.get('IMAP_FOLDER')!r}")
    for key, expected in LOCAL_DEFAULTS.items():
        if values.get(key) != expected:
            problems.append(f"{key} must stay at the local default {expected}")
    forbid(
        text,
        "gemini-4-hydrogen",
        problems,
        ".env.example must not name gemini-4-hydrogen",
    )
    for key, value in values.items():
        if EMAIL.search(value):
            problems.append(f"{key} must not contain an email address")
    finish(problems)


def test_root_readme_documents_worker_mail_and_hiring_room():
    text, problems = load("README.md")
    need(text, "python -m app.worker", problems, "the scorer is python -m app.worker")
    need(
        text,
        "--every",
        problems,
        "the worker, mail poller, and Hiring Room poller take --every",
    )
    need(text, "--once", problems, "each process accepts --once")
    need_re(
        text,
        r"defaults? to 5\b|default 5\b",
        problems,
        "the worker sleeps --every seconds and defaults to 5",
    )
    need_re(
        text,
        r"pending",
        problems,
        "the worker scores pending applications still in New",
    )
    need_re(
        text,
        r"API process|inside the API",
        problems,
        "adding an application schedules the same drain inside the API process",
    )
    need(
        text, "drain", problems, "the UI path drains pending scores in the API process"
    )
    need(
        text,
        "/rescore",
        problems,
        "POST /api/applications/{id}/rescore sets scoring back to pending",
    )
    need_re(text, r"does not drain|doesn't drain", problems, "rescore does not drain")
    need_re(text, r"no Rescore button", problems, "there is no Rescore button")
    need(
        text,
        "python -m app.email_ingest",
        problems,
        "mail polling is python -m app.email_ingest",
    )
    need(
        text,
        "python -m app.hiring_room",
        problems,
        "Hiring Room polling is python -m app.hiring_room",
    )
    for anchor, label in (
        ("python -m app.email_ingest", "mail"),
        ("python -m app.hiring_room", "Hiring Room"),
    ):
        if not mentions_near(text, anchor, r"exit(?:s| code)?(?: with)? 2\b"):
            problems.append(f"{label} exits 2 when its required settings are missing")
        if not mentions_near(text, anchor, r"defaults? to 60\b|default 60\b"):
            problems.append(f"{label} --every defaults to 60")
    need(text, "PDF", problems, "mail stores PDF attachments")
    need(text, "DOCX", problems, "mail stores DOCX attachments")
    need_re(text, r"unread", problems, "other mail stays unread")
    need_re(
        text,
        r"mark(?:s|ed)? (?:the message|it) read",
        problems,
        "a stored or already-known CV marks the message read",
    )
    need_re(
        text, r"source\s*=\s*email", problems, "mail opens source=email applications"
    )
    need_re(
        text,
        r"case-insensitive",
        problems,
        "the subject must equal the position title, case-insensitive",
    )
    need_re(text, r"whitespace", problems, "subject matching collapses whitespace")
    need(
        text,
        "HIRING_ROOM_VACANCY_POSITIONS",
        problems,
        "the vacancy map is HIRING_ROOM_VACANCY_POSITIONS",
    )
    need(
        text,
        "vacancyId:positionId",
        problems,
        "the map is comma-separated vacancyId:positionId",
    )
    need_re(
        text,
        r"source\s*=\s*job_posting",
        problems,
        "a mapped open position opens source=job_posting",
    )
    need_re(
        text,
        r"opens no application",
        problems,
        "an empty map, unknown vacancy, or closed position opens no application",
    )
    need(text, "Run now", problems, "Sources → Run now calls one --once poll")
    finish(problems)


def test_root_readme_usage_matches_the_screens():
    text, problems = load("README.md")
    need(text, "/login", problems, "unauthenticated visitors are sent to /login")
    need(text, "/positions", problems, "after login the app lands on /positions")
    for label in ("Positions", "Candidates", "Sources", "Log out"):
        need(text, label, problems, f"the nav includes {label}")
    need(text, "Recruiting", problems, "the header brand is Recruiting")
    need(text, "Values profile", problems, "new position asks for a values profile")
    for weight in ("0.5", "0.2", "0.3"):
        need(text, weight, problems, f"the weight defaults include {weight}")
    need(text, "sum to 1", problems, "weights are scaled so they sum to 1")
    need_re(
        text,
        r"[Hh]ard floor.{0,40}\b50\b|\b50\b.{0,20}[Hh]ard floor",
        problems,
        "hard floor defaults to 50",
    )
    need_re(
        text,
        r"[Tt]hreshold.{0,40}\b65\b|\b65\b.{0,20}[Tt]hreshold",
        problems,
        "threshold defaults to 65",
    )
    need_re(
        text,
        r"positions are open|new positions.{0,30}open",
        problems,
        "new positions are open",
    )
    need(text, "Edit", problems, "the position list offers Edit")
    need(text, "Pipeline", problems, "the position list offers Pipeline")
    need(text, "Banner", problems, "the position page has a Banner button")
    need(
        text,
        "/api/positions/{id}/close",
        problems,
        "POST /api/positions/{id}/close sets status closed",
    )
    need_re(
        text,
        r"no (?:control|button|UI).{0,40}close|cannot close|no control in the UI",
        problems,
        "there is no control in the UI to close a position",
    )
    need_re(
        text,
        r"closed position.{0,80}reject|rejects new applications",
        problems,
        "a closed position rejects new applications",
    )
    need(text, "PDF", problems, "CV upload accepts PDF")
    need(text, "DOCX", problems, "CV upload accepts DOCX")
    need_re(text, r"10\s*MB", problems, "each CV is at most 10 MB")
    need_re(
        text,
        r"50 files|maximum of 50|max(?:imum)? 50|up to 50",
        problems,
        "upload accepts at most 50 files",
    )
    for word in ("created", "duplicate", "error"):
        need_re(text, word, problems, f"the upload form reports {word}")
    need_re(
        text,
        r"hash",
        problems,
        "a duplicate is the same file hash, email, or LinkedIn URL",
    )
    need(text, "LinkedIn", problems, "duplicate detection includes the LinkedIn URL")
    need_re(
        text,
        r"unnamed|does not ask for a name|no name",
        problems,
        "a manual upload does not ask for a name, so the row stays unnamed until edited",
    )
    need_re(
        text,
        r"[Ss]earch.{0,60}(name|email)|(name|email).{0,60}[Ss]earch",
        problems,
        "search matches name or email",
    )
    for field in ("Phone", "Open CV", "Delete candidate"):
        need(text, field, problems, f"the candidate page includes {field}")
    need_re(
        text,
        r"existing candidate",
        problems,
        "saving a duplicate email or LinkedIn points at the existing candidate",
    )
    finish(problems)


def test_root_readme_explains_pipeline_and_other_screens():
    text, problems = load("README.md")
    order = stage_order_problem(text, DISPLAY_STAGES, "the nine pipeline stages")
    if order:
        problems.append(order)
    need_re(
        text,
        r"\b100\b",
        problems,
        "Add candidate offers the first page only, up to 100",
    )
    need_re(text, r"no search", problems, "the Add candidate dialog has no search")
    for source in ("LinkedIn", "Job posting", "Email", "Manual", "Referral"):
        need(text, source, problems, f"Add candidate offers the source {source}")
    need_re(
        text,
        r"[Rr]eferral.{0,80}referrer|referrer",
        problems,
        "Referral requires a referrer and other sources must not send one",
    )
    for status in ("pending", "running", "done", "failed"):
        need_re(text, rf"\b{status}\b", problems, f"cards show scoring status {status}")
    need_re(
        text,
        r"3 seconds",
        problems,
        "the board refetches about every 3 seconds while a card is pending or running",
    )
    need_re(
        text,
        r"Below threshold.{0,80}Shortlisted",
        problems,
        "Below threshold → Shortlisted only, with a reason",
    )
    need_re(
        text,
        r"Needs review.{0,80}New",
        problems,
        "Needs review → New only, with a reason, which queues scoring again",
    )
    need_re(
        text,
        r"with a reason",
        problems,
        "Below threshold and Needs review moves require a reason",
    )
    need_re(
        text, r"refused", problems, "any other move is refused and the card stays put"
    )
    need_re(
        text,
        r"stays put|card stays",
        problems,
        "a refused move leaves the card where it is",
    )
    need_re(
        text,
        r"while scoring is running",
        problems,
        "Remove is refused while scoring is running",
    )
    need_re(
        text,
        r"must-haves?.{0,80}Rejected",
        problems,
        "missing must-haves go to Rejected",
    )
    need_re(
        text,
        r"unclear.{0,60}Needs review",
        problems,
        "unclear must-haves go to Needs review",
    )
    need_re(
        text,
        r"0[-–]100|0 to 100",
        problems,
        "scores are 0–100 for hard, soft, and cultural",
    )
    need_re(
        text,
        r"cultural.{0,50}unset|unset.{0,30}cultural|blank values",
        problems,
        "a blank values profile leaves cultural unset",
    )
    need_re(
        text,
        r"weighted.{0,60}threshold",
        problems,
        "passed means weighted score >= threshold and hard >= hard floor",
    )
    need_re(
        text,
        r"does not delete",
        problems,
        "failing the threshold moves the application to Below threshold and does not delete it",
    )
    need(
        text,
        "Not triaged yet",
        problems,
        "the application page shows triage, or Not triaged yet",
    )
    need_re(
        text,
        r"interview questions",
        problems,
        "highlights include interview questions that can be copied",
    )
    need_re(
        text,
        r"Generate highlights.{0,100}Below threshold|Below threshold.{0,100}Generate highlights",
        problems,
        "Generate highlights is shown only while the stage is Below threshold",
    )
    need_re(
        text,
        r"shows the error|failed score.{0,80}error",
        problems,
        "a failed score stays on the application and shows the error",
    )
    need_re(
        text,
        r"not configured",
        problems,
        "unconfigured Mail and Hiring Room say they are not configured on the server",
    )
    need_re(
        text,
        r"LinkedIn.{0,80}no integration|no LinkedIn integration",
        problems,
        "LinkedIn has no integration",
    )
    need(
        text,
        "Easy Apply",
        problems,
        "Easy Apply mail with a CV attached is picked up by Mail",
    )
    need(
        text, "banner-position-", problems, "Banner downloads banner-position-<id>.png"
    )
    need(
        text,
        "Style references",
        problems,
        "Banner names the Style references file field",
    )
    need(
        text,
        "Images that must appear",
        problems,
        "Banner names the Images that must appear file field",
    )
    need_re(text, r"not stored", problems, "the banner is not stored")
    need_re(
        text,
        r"not saved",
        problems,
        "job-description edits in the banner dialog are not saved",
    )
    need_re(
        text,
        r"at most 4|no more than 4|up to 4",
        problems,
        "Banner accepts at most 4 images",
    )
    for kind in ("PNG", "JPEG", "WebP"):
        need(text, kind, problems, f"Banner accepts {kind} images")
    need_re(
        text,
        r"banner-position-.{0,500}10\s*MB|10\s*MB.{0,200}banner",
        problems,
        "each banner image is capped at 10 MB",
    )
    finish(problems)


def test_root_readme_lists_real_check_commands():
    text, problems = load("README.md")
    need(text, "python -m pytest -q", problems, "backend tests are python -m pytest -q")
    need(
        text,
        "python -m ruff check .",
        problems,
        "backend lint is python -m ruff check .",
    )
    need(
        text,
        "python -m ruff format",
        problems,
        "backend format is python -m ruff format",
    )
    need(text, "npm test -- --run", problems, "frontend tests are npm test -- --run")
    need(text, "npx tsc --noEmit", problems, "frontend typecheck is npx tsc --noEmit")
    need(
        text,
        "npm run build",
        problems,
        "npm run build is the frontend production build",
    )
    need_re(text, r"not a deploy", problems, "npm run build is not a deploy")
    need_re(
        text,
        r"(must not|do not|never) call",
        problems,
        "tests must not call the real Anthropic, Gemini, or IMAP APIs",
    )
    for api in ("Anthropic", "Gemini", "IMAP"):
        need(text, api, problems, f"tests must not call the real {api} API")
    need_re(
        text,
        r"uniquely named",
        problems,
        "tests create a uniquely named database and bucket and drop them afterward",
    )
    need_re(
        text,
        r"\bbucket\b",
        problems,
        "tests that need MinIO create a uniquely named bucket",
    )
    need_re(
        text, r"\bdrop\b", problems, "tests drop the database and bucket they created"
    )
    need_re(text, r"fixed", problems, "tests must not use a fixed database name")
    need_re(
        text,
        r"compose port",
        problems,
        "tests must not use ports other than the compose ports",
    )
    forbid(
        text,
        "qa.sh",
        problems,
        "do not document scripts/qa.sh; its status output prints a generated password",
    )
    finish(problems)


def test_root_readme_says_this_branch_does_not_deploy():
    text, problems = load("README.md")
    need_re(text, r"does not deploy", problems, "this branch does not deploy")
    need_re(text, r"no Dockerfile", problems, "there is no Dockerfile")
    need_re(text, r"no GitHub Actions", problems, "there is no GitHub Actions workflow")
    need_re(text, r"no deploy script", problems, "there is no deploy script")
    need_re(text, r"[Ss]taging", problems, "staging is not set up")
    need_re(text, r"[Pp]roduction", problems, "production is not set up")
    need_re(text, r"not set up", problems, "staging and production are not set up")
    need(text, "MinIO", problems, "local blobs are MinIO through the S3 settings")
    forbid_hosts(text, problems, "README.md")
    forbid_re(
        text, r"\bR2\b", problems, "README.md must not name R2 as a production target"
    )
    forbid_re(
        text,
        r"pull request 39|\bPR 39\b",
        problems,
        "README.md must not mention pull request 39",
    )
    finish(problems)


def test_backend_readme_points_at_root_and_drops_forbidden_model():
    text, problems = load("backend/README.md")
    pointer = re.compile(
        r"install.{0,80}run.{0,80}use.{0,200}\.\./README\.md"
        r"|\.\./README\.md.{0,200}install.{0,80}run.{0,80}use",
        re.IGNORECASE | re.DOTALL,
    )
    if pointer.search(text) is None:
        problems.append(
            "the setup section must point at ../README.md for install, run, and use"
        )
    forbid_hosts(text, problems, "backend/README.md")
    forbid_re(
        text,
        EMAIL.pattern,
        problems,
        "backend/README.md must not contain an email address",
    )
    need_re(
        text,
        r"(?s)app/routers/.{0,160}router",
        problems,
        "keep the note that each module in app/routers/ must expose router",
    )
    need_re(
        text,
        r"automatic",
        problems,
        "keep the note that those routers are included automatically",
    )
    command_prefixes = (
        "pip install",
        "docker compose",
        "uvicorn ",
        "python -m uvicorn",
        "python -m alembic",
        "python -m pytest",
        "python -m ruff",
        "python -m app.",
        "cp .env",
        "npm ",
    )
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        for prefix in command_prefixes:
            if stripped.startswith(prefix):
                problems.append(
                    f"setup repeats a command instead of pointing at the root README: {stripped}"
                )
                break
    finish(problems)


def test_product_operating_context_lists_nine_stages():
    text, problems = load("PRODUCT.md")
    if OPERATING_HEADING not in text or CAPABILITIES_HEADING not in text:
        problems.append(
            "PRODUCT.md must keep the Operating Context and Capabilities headings"
        )
        finish(problems)
    before, rest = text.split(OPERATING_HEADING, 1)
    body, _after = rest.split(CAPABILITIES_HEADING, 1)
    if before + OPERATING_HEADING != PRODUCT_BEFORE:
        problems.append(
            "only the Operating Context stage sentence may change; earlier sections were rewritten"
        )
    tail = CAPABILITIES_HEADING + text.split(CAPABILITIES_HEADING, 1)[1]
    if tail != PRODUCT_AFTER:
        problems.append(
            "only the Operating Context stage sentence may change; later sections were rewritten"
        )
    if CANDIDATES_SENTENCE not in body:
        problems.append(
            "keep the sentence that candidates arrive by LinkedIn, job posting, email, manual upload or referral"
        )
        stage = body.strip()
        trailing = ""
    else:
        stage = body[: body.find(CANDIDATES_SENTENCE)].strip()
        trailing = body[
            body.find(CANDIDATES_SENTENCE) + len(CANDIDATES_SENTENCE) :
        ].strip()
    if trailing:
        problems.append(
            "Operating Context must not add text after the candidates sentence"
        )
    if stage.count(".") != 1:
        problems.append("replace only the one stage sentence in Operating Context")
    forbid(
        text, "8 stages", problems, "PRODUCT.md must not say the pipeline has 8 stages"
    )
    forbid_re(
        text,
        r"eight stages",
        problems,
        "PRODUCT.md must not say the pipeline has eight stages",
    )
    if not in_order(stage, DISPLAY_STAGES):
        missing = [name for name in DISPLAY_STAGES if name not in stage]
        if missing:
            problems.append(
                "Operating Context is missing stages: " + ", ".join(missing)
            )
        else:
            problems.append(
                "Operating Context must list the stages in board order: "
                + ", ".join(DISPLAY_STAGES)
            )
    if not in_order(stage, STORED_STAGES):
        missing = [name for name in STORED_STAGES if name not in stage]
        if missing:
            problems.append(
                "Operating Context is missing stored stage values: "
                + ", ".join(missing)
            )
        else:
            problems.append(
                "stored stage values must be in board order: "
                + ", ".join(STORED_STAGES)
            )
    need(
        stage,
        "stored as",
        problems,
        "name the stored values: new, needs_review, scored, below_threshold, shortlisted, interview, offer, hired, rejected",
    )
    finish(problems)
