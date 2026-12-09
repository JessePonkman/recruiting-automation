"""Tests for POST /api/sources/{source}/run endpoints.

Plan steps 1-4 live here. These tests FAIL until sources.py is implemented because
the route does not exist yet (the app returns 404 for unknown paths).
"""
import imaplib
import socket
import threading
import time
import uuid
from contextlib import contextmanager

import pytest
import uvicorn
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_email_ingest import (
    FakeServer,
    FakeStorage,
    make_mail,
    script_llm,
    unique_email,
    unique_pdf,
)
from test_hiring_room import CREDS, VACANCY
from test_scoring import GOOD_HIGHLIGHTS, GOOD_SCORES, TRIAGE_PASS

from app.auth import create_access_token
from app.db import get_db
from app.hiring_room_mock import create_app as create_hr_mock
from app.main import create_app
from app.models import Application, Candidate, Position, User

# ---------------------------------------------------------------------------
# Shared helpers / fixtures
# ---------------------------------------------------------------------------

JWT_SECRET = "test-secret-for-sources"  # secret-scan: ignore


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", JWT_SECRET)


@pytest.fixture
def sources_engine(empty_database, alembic_cfg):
    """Unique database per test – never touches a fixed schema."""
    command.upgrade(alembic_cfg(empty_database), "head")
    return empty_database


@pytest.fixture
def imap_server(monkeypatch):
    """Patch imaplib.IMAP4_SSL with FakeServer; returns the server for assertions."""
    server = FakeServer()
    monkeypatch.setattr(imaplib, "IMAP4_SSL", server.connect)
    return server


def _make_client(engine):
    """Return a (TestClient, FakeStorage) pair wired to *engine* and in-memory blobs.

    Overrides get_db so the route's session is backed by the test database.
    Overrides get_storage (from app.routers.candidates, re-used by sources.py)
    so no S3 / MinIO calls are made.
    """
    app = create_app()
    fake_store = FakeStorage()

    def _get_db():
        with Session(engine) as session:
            yield session

    def _get_storage():
        return fake_store

    app.dependency_overrides[get_db] = _get_db

    # The implementer will use get_storage from app.routers.candidates; we override it
    # so the dependency injector picks up our fake regardless of how it is imported.
    from app.routers.candidates import get_storage
    app.dependency_overrides[get_storage] = _get_storage

    return TestClient(app), fake_store


def _auth_header(engine) -> dict[str, str]:
    """Create a user in *engine* and return a valid Bearer header."""
    with Session(engine) as db:
        user = User(
            email=f"hr-src-{uuid.uuid4().hex[:10]}@example.com",
            password_hash="x",
        )
        db.add(user)
        db.commit()
        token = create_access_token(user.id)
    return {"Authorization": f"Bearer {token}"}


def _silence_llm(monkeypatch):
    """Blank API keys so no real LLM client is ever initialised."""
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")


# ---------------------------------------------------------------------------
# Step 1 – auth guard
# ---------------------------------------------------------------------------


def test_mail_run_without_token_returns_401(sources_engine, monkeypatch):
    """POST /api/sources/mail/run with no bearer token must return 401."""
    _silence_llm(monkeypatch)
    client, _ = _make_client(sources_engine)
    r = client.post("/api/sources/mail/run")
    assert r.status_code == 401


def test_mail_run_without_token_does_not_touch_imap(sources_engine, imap_server, monkeypatch):
    """When auth fails the worker must never be called – returns 401 and no IMAP connection is made."""
    monkeypatch.setenv("IMAP_HOST", "imap.example.test")
    monkeypatch.setenv("IMAP_USER", "hr-user")
    monkeypatch.setenv("IMAP_PASSWORD", "pw")
    client, _ = _make_client(sources_engine)
    r = client.post("/api/sources/mail/run")  # no auth header
    assert r.status_code == 401  # auth guard fires before any worker code
    assert imap_server.hosts == []


# ---------------------------------------------------------------------------
# Step 2 – successful mail pass via the route
# ---------------------------------------------------------------------------


def test_mail_run_stores_candidate_marks_mail_read_and_returns_ok(
    sources_engine, imap_server, monkeypatch
):
    """POST /api/sources/mail/run with valid auth and IMAP env:
    - calls the email_ingest worker once
    - stores the candidate in the per-session test database
    - marks the mail read on the IMAP server
    - returns 200 {"source":"mail","status":"ok"}
    No real IMAP, Anthropic or Gemini calls are made.
    """
    _silence_llm(monkeypatch)
    monkeypatch.setenv("IMAP_HOST", "imap.example.test")
    monkeypatch.setenv("IMAP_USER", "hr-user")
    monkeypatch.setenv("IMAP_PASSWORD", "env-only-password")

    email = unique_email()
    imap_server.messages["1"] = make_mail(
        "1", f"Jane Doe <{email}>", [("cv.pdf", unique_pdf())]
    ).raw

    client, _storage = _make_client(sources_engine)
    headers = _auth_header(sources_engine)

    r = client.post("/api/sources/mail/run", headers=headers)

    assert r.status_code == 200
    assert r.json() == {"source": "mail", "status": "ok"}

    with Session(sources_engine) as db:
        candidates = list(
            db.scalars(select(Candidate).where(Candidate.email == email))
        )
    assert len(candidates) == 1
    assert imap_server.seen == {"1"}


# ---------------------------------------------------------------------------
# Step 3 – error mapping for mail
# ---------------------------------------------------------------------------


def test_mail_run_missing_env_returns_503_with_safe_detail(
    sources_engine, imap_server, monkeypatch
):
    """IMAP_HOST/USER/PASSWORD unset → 503 'Mail is not configured on the server'.
    No IMAP connection is attempted.
    """
    for name in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)

    client, _ = _make_client(sources_engine)
    headers = _auth_header(sources_engine)

    r = client.post("/api/sources/mail/run", headers=headers)

    assert r.status_code == 503
    assert r.json()["detail"] == "Mail is not configured on the server"
    # No IMAP connection was attempted
    assert imap_server.hosts == []


def test_mail_503_detail_contains_no_secrets_or_urls(sources_engine, monkeypatch):
    """The 503 detail text must not leak env values, tokens or URLs."""
    for name in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)

    client, _ = _make_client(sources_engine)
    headers = _auth_header(sources_engine)
    r = client.post("/api/sources/mail/run", headers=headers)

    # Route must exist and return 503 (not 404) before we can inspect the detail
    assert r.status_code == 503, f"expected 503 (route missing?), got {r.status_code}"
    detail = r.json()["detail"]
    assert "http" not in detail.lower(), "detail must not contain a URL"
    assert "Bearer" not in detail, "detail must not contain the token"
    assert "@" not in detail, "detail must not contain credentials"


def test_mail_run_imap_oserror_returns_502(
    sources_engine, imap_server, monkeypatch
):
    """A fake IMAP that raises OSError on connect → 502 'Mail poll failed; check the server log'."""
    _silence_llm(monkeypatch)
    monkeypatch.setenv("IMAP_HOST", "imap.example.test")
    monkeypatch.setenv("IMAP_USER", "hr-user")
    monkeypatch.setenv("IMAP_PASSWORD", "pw")
    imap_server.connect_failures = 1  # FakeServer.connect raises OSError on first attempt

    client, _ = _make_client(sources_engine)
    headers = _auth_header(sources_engine)

    r = client.post("/api/sources/mail/run", headers=headers)

    assert r.status_code == 502
    assert r.json()["detail"] == "Mail poll failed; check the server log"


# ---------------------------------------------------------------------------
# Step 4 – hiring-room route and linkedin 404
# ---------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_port(port: int) -> None:
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                return
        except OSError:
            time.sleep(0.02)
    raise RuntimeError(f"mock did not listen on {port}")


@contextmanager
def _live(app):
    port = _free_port()
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="error", access_log=False
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _wait_port(port)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.fixture
def hr_mock_app():
    return create_hr_mock(vacancy_id=VACANCY)


@pytest.fixture
def hr_base_url(hr_mock_app):
    with _live(hr_mock_app) as url:
        yield url


def test_hiring_room_run_stores_postulants_and_opens_job_posting_applications(
    sources_engine, hr_base_url, hr_mock_app, monkeypatch
):
    """POST /api/sources/hiring-room/run with the in-process mock and VACANCY mapped to
    an open position → 200 {"source":"hiring-room","status":"ok"}, candidates stored,
    at least one application with source=job_posting.
    Scoring is scripted so no real LLM is called.
    """
    script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    monkeypatch.setenv("HIRING_ROOM_BASE_URL", hr_base_url)
    for key, value in CREDS.items():
        monkeypatch.setenv(key, value)

    # Map VACANCY → open position
    with Session(sources_engine) as db:
        position = Position(
            title="Backend engineer",
            jd_text="Build Python services.",
            values_profile="Takes ownership.",
            status="open",
            scoring_config={},
        )
        db.add(position)
        db.commit()
        position_id = position.id

    monkeypatch.setenv("HIRING_ROOM_VACANCY_POSITIONS", f"{VACANCY}:{position_id}")

    client, _ = _make_client(sources_engine)
    headers = _auth_header(sources_engine)

    r = client.post("/api/sources/hiring-room/run", headers=headers)

    assert r.status_code == 200
    assert r.json() == {"source": "hiring-room", "status": "ok"}

    with Session(sources_engine) as db:
        candidates = list(db.scalars(select(Candidate)))
        apps = list(db.scalars(select(Application)))

    assert len(candidates) >= 1
    assert any(a.source == "job_posting" for a in apps)


def test_hiring_room_run_missing_env_returns_503(sources_engine, monkeypatch):
    """Missing HIRING_ROOM_* env → 503 'Hiring Room is not configured on the server'."""
    for name in (
        "HIRING_ROOM_BASE_URL",
        "HIRING_ROOM_CLIENT_ID",
        "HIRING_ROOM_CLIENT_SECRET",
        "HIRING_ROOM_USERNAME",
        "HIRING_ROOM_PASSWORD",
    ):
        monkeypatch.delenv(name, raising=False)

    client, _ = _make_client(sources_engine)
    headers = _auth_header(sources_engine)

    r = client.post("/api/sources/hiring-room/run", headers=headers)

    assert r.status_code == 503
    assert r.json()["detail"] == "Hiring Room is not configured on the server"


def test_hiring_room_run_connection_failure_returns_502(sources_engine, monkeypatch):
    """When the Hiring Room host refuses the connection the route returns 502."""
    _silence_llm(monkeypatch)
    # Point at a port where nothing is listening
    dead_port = _free_port()  # bind + release; nothing will listen there
    monkeypatch.setenv("HIRING_ROOM_BASE_URL", f"http://127.0.0.1:{dead_port}")
    for key, value in CREDS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("HIRING_ROOM_VACANCY_POSITIONS", "")

    client, _ = _make_client(sources_engine)
    headers = _auth_header(sources_engine)

    r = client.post("/api/sources/hiring-room/run", headers=headers)

    assert r.status_code == 502
    assert r.json()["detail"] == "Hiring Room poll failed; check the server log"


def test_linkedin_run_returns_404(sources_engine, monkeypatch):
    """POST /api/sources/linkedin/run with a valid token must return 404 (no such source)."""
    _silence_llm(monkeypatch)
    client, _ = _make_client(sources_engine)
    headers = _auth_header(sources_engine)

    r = client.post("/api/sources/linkedin/run", headers=headers)

    assert r.status_code == 404
