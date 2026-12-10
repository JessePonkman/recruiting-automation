"""
End-to-end CLI verify for the mail-subject-match feature.

Runs the real `python -m app.email_ingest --once` via runpy.run_module so the
full code path is exercised.  IMAP and both LLM clients are stubbed; Postgres
and MinIO are real (compose services).  The test owns a uniquely named temp
database and bucket that are dropped/deleted after the test.
"""

import imaplib
import logging
import runpy
import sys
import uuid
from contextlib import contextmanager
from email.message import EmailMessage
from pathlib import Path

import boto3
import pytest
from alembic import command
from alembic.config import Config
from botocore.config import Config as BotoConfig
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

# Import scripted payloads and the FakeClient from the scoring unit tests.
from test_scoring import GOOD_HIGHLIGHTS, GOOD_SCORES, TRIAGE_PASS, FakeClient

from app.db import database_url
from app.db import session_maker as _session_maker_fn
from app.models import Application, Candidate, Position, StageEvent
from app.routers.candidates import get_storage as _get_storage_fn

FIXTURES = Path(__file__).parent / "fixtures"
BACKEND_DIR = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Infrastructure helpers
# ---------------------------------------------------------------------------


def _pg_server_url():
    """Base postgres URL (the compose Postgres) with no specific database."""
    from app.config import Settings

    return database_url(Settings().DATABASE_URL)


@contextmanager
def _temp_db():
    """Create a unique temp database, yield its engine, drop it on exit."""
    name = f"test_e2e_{uuid.uuid4().hex[:12]}"
    admin = create_engine(_pg_server_url(), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    engine = create_engine(_pg_server_url().set(database=name))
    try:
        yield name, engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@contextmanager
def _temp_bucket():
    """Create a unique MinIO bucket, yield its name, delete it on exit."""
    from app.config import Settings

    settings = Settings()
    bucket = f"test-e2e-{uuid.uuid4().hex[:12]}"
    client = boto3.client(
        "s3",
        endpoint_url=settings.S3_ENDPOINT_URL,
        aws_access_key_id=settings.S3_ACCESS_KEY,
        aws_secret_access_key=settings.S3_SECRET_KEY,
        region_name=settings.S3_REGION,
        config=BotoConfig(s3={"addressing_style": "path"}),
    )
    client.create_bucket(Bucket=bucket)
    try:
        yield bucket
    finally:
        # Delete all objects first, then the bucket
        resp = client.list_objects_v2(Bucket=bucket)
        for obj in resp.get("Contents", []):
            client.delete_object(Bucket=bucket, Key=obj["Key"])
        client.delete_bucket(Bucket=bucket)


def _run_migrations(engine):
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option(
        "sqlalchemy.url",
        engine.url.render_as_string(hide_password=False).replace("%", "%%"),
    )
    command.upgrade(cfg, "head")


def _insert_position(engine, title, status="open") -> int:
    with Session(engine) as db:
        pos = Position(
            title=title,
            jd_text=f"{title} job description.",
            values_profile="Takes ownership of incidents.",
            status=status,
            scoring_config={},
        )
        db.add(pos)
        db.commit()
        return pos.id


def _applications_for_email(engine, email: str) -> list[Application]:
    with Session(engine) as db:
        cand_ids = select(Candidate.id).where(Candidate.email == email)
        return list(
            db.scalars(
                select(Application)
                .where(Application.candidate_id.in_(cand_ids))
                .order_by(Application.id)
            )
        )


def _stage_events(engine, app_id: int) -> list[StageEvent]:
    with Session(engine) as db:
        return list(
            db.scalars(
                select(StageEvent)
                .where(StageEvent.application_id == app_id)
                .order_by(StageEvent.id)
            )
        )


def _candidate_for_email(engine, email: str) -> Candidate | None:
    with Session(engine) as db:
        return db.scalar(select(Candidate).where(Candidate.email == email))


# ---------------------------------------------------------------------------
# FakeServer  (identical to the one in test_email_ingest.py)
# ---------------------------------------------------------------------------


class FakeServer:
    """Fake imaplib.IMAP4_SSL; serves messages from a dict, records seen uids."""

    def __init__(self):
        self.messages: dict[str, bytes] = {}
        self.seen: set[str] = set()
        self.hosts: list[str] = []

    def connect(self, host, ssl_context=None):
        self.hosts.append(host)
        return _FakeConnection(self)


class _FakeConnection:
    def __init__(self, server: FakeServer):
        self.server = server

    def login(self, user, password):
        return ("OK", [b"logged in"])

    def select(self, folder):
        return ("OK", [b"1"])

    def uid(self, command, *args):
        s = self.server
        if command == "SEARCH":
            unseen = [u for u in s.messages if u not in s.seen]
            return ("OK", [" ".join(unseen).encode()])
        if command == "FETCH":
            uid, _spec = args
            return (
                "OK",
                [(f"{uid} (UID {uid} BODY[] {{1}}".encode(), s.messages[uid])],
            )
        if command == "STORE":
            s.seen.add(args[0])
            return ("OK", [b"stored"])
        raise AssertionError(f"unexpected IMAP command {command}")

    def logout(self):
        return ("BYE", [b"bye"])


# ---------------------------------------------------------------------------
# Message builders
# ---------------------------------------------------------------------------


def _mail_bytes(
    from_: str, subject: str, attachments=(), *, to: str | None = None
) -> bytes:
    msg = EmailMessage()
    msg["From"] = from_
    msg["Subject"] = subject
    if to:
        msg["To"] = to
    msg.set_content("Please find my CV attached.")
    for filename, data in attachments:
        msg.add_attachment(
            data, maintype="application", subtype="octet-stream", filename=filename
        )
    return msg.as_bytes()


def _unique_pdf() -> bytes:
    return b"%PDF-1.4\n" + uuid.uuid4().hex.encode() + b"\n%%EOF\n"


# ---------------------------------------------------------------------------
# The end-to-end test
# ---------------------------------------------------------------------------


def test_e2e_cli_subject_match(monkeypatch, caplog):
    """
    Full CLI run via runpy.run_module.

    Five messages → Ada (1 app: Backend engineer), Bea (1 app: Data analyst),
    Cy (candidate only, no match), Di (candidate only, closed),
    Ed (no candidate, no attachment).
    """
    with _temp_db() as (db_name, engine), _temp_bucket() as bucket_name:
        _run_migrations(engine)

        # Insert positions
        be_id = _insert_position(engine, "Backend engineer", "open")
        da_id = _insert_position(engine, "Data analyst", "open")
        pe_id = _insert_position(engine, "Platform engineer", "open")
        pd_id = _insert_position(engine, "Product designer", "closed")

        # Build the five messages
        fake_server = FakeServer()
        ada_email = f"ada-{uuid.uuid4().hex[:8]}@example.test"
        bea_email = f"bea-{uuid.uuid4().hex[:8]}@example.test"
        cy_email = f"cy-{uuid.uuid4().hex[:8]}@example.test"
        di_email = f"di-{uuid.uuid4().hex[:8]}@example.test"
        ed_email = f"ed-{uuid.uuid4().hex[:8]}@example.test"

        fake_server.messages["1"] = _mail_bytes(
            f"Ada Lovelace <{ada_email}>",
            "backend   ENGINEER",
            [("cv.pdf", (FIXTURES / "cv_sample.pdf").read_bytes())],
        )
        fake_server.messages["2"] = _mail_bytes(
            f"Bea Turing <{bea_email}>",
            "Data analyst",
            [("cv.docx", (FIXTURES / "cv_sample.docx").read_bytes())],
        )
        fake_server.messages["3"] = _mail_bytes(
            f"Cy Jones <{cy_email}>",
            f"Hello there [POS-{be_id}]",
            [("cv.pdf", _unique_pdf())],
            to=f"jobs+{be_id}@company.test",
        )
        fake_server.messages["4"] = _mail_bytes(
            f"Di Smith <{di_email}>",
            "Product designer",
            [("cv.pdf", _unique_pdf())],
        )
        fake_server.messages["5"] = _mail_bytes(
            f"Ed Brown <{ed_email}>",
            "Data analyst",
        )

        # 2 applications: triage + score + highlights each = 6 LLM calls
        fake_client = FakeClient(
            TRIAGE_PASS,
            GOOD_SCORES,
            GOOD_HIGHLIGHTS,
            TRIAGE_PASS,
            GOOD_SCORES,
            GOOD_HIGHLIGHTS,
        )

        from app.llm import structured as llm_structured

        def patched_structured(prompt, system, schema, model=None, client=None):
            return llm_structured(
                prompt, system, schema, model=model, client=client or fake_client
            )

        # Patch env vars
        # Build a postgres URL pointing at the temp DB (keep the same host/port/user/pass)
        base = _pg_server_url()
        temp_db_url = (
            f"postgresql://recruiting:recruiting@{base.host}:{base.port}/{db_name}"
        )
        monkeypatch.setenv("DATABASE_URL", temp_db_url)
        monkeypatch.setenv("S3_BUCKET", bucket_name)
        monkeypatch.setenv("IMAP_HOST", "imap.example.test")
        monkeypatch.setenv("IMAP_USER", "hr-user")
        monkeypatch.setenv("IMAP_PASSWORD", "app-password")

        # Clear lru_caches so the production code picks up the new env vars
        _session_maker_fn.cache_clear()
        _get_storage_fn.cache_clear()

        # Monkeypatch IMAP
        monkeypatch.setattr(imaplib, "IMAP4_SSL", fake_server.connect)

        # Monkeypatch scoring, highlights, and triage (never call the real API)
        monkeypatch.setattr("app.scoring.structured", patched_structured)
        monkeypatch.setattr("app.highlights.structured", patched_structured)
        monkeypatch.setattr("app.triage.structured", patched_structured)

        # Run the real module entry point
        saved_argv = sys.argv[:]
        sys.argv = ["app.email_ingest", "--once"]
        try:
            with caplog.at_level(logging.INFO), pytest.raises(SystemExit) as exc_info:
                runpy.run_module("app.email_ingest", run_name="__main__")
        finally:
            sys.argv = saved_argv
            # Always restore caches so other tests are not affected
            _session_maker_fn.cache_clear()
            _get_storage_fn.cache_clear()

        # ---------------------------------------------------------------
        # Assertions
        # ---------------------------------------------------------------

        # Exit 0
        assert exc_info.value.code == 0, f"exit code was {exc_info.value.code}"

        # Ada: exactly one application, for Backend engineer only
        ada_apps = _applications_for_email(engine, ada_email)
        assert len(ada_apps) == 1, f"Ada: expected 1 app, got {len(ada_apps)}"
        ada_app = ada_apps[0]
        assert ada_app.position_id == be_id, "Ada's app must be for Backend engineer"
        assert ada_app.position_id != pe_id, "Ada must NOT have Platform engineer"
        assert ada_app.source == "email"
        assert ada_app.referrer is None
        assert ada_app.stage == "scored"
        assert ada_app.scoring_status == "done"
        ada_events = _stage_events(engine, ada_app.id)
        assert [(e.from_stage, e.to_stage, e.by_user_id) for e in ada_events] == [
            (None, "new", None),
            ("new", "scored", None),
        ], f"Ada events mismatch: {ada_events}"

        # Bea: exactly one application (Data analyst)
        bea_apps = _applications_for_email(engine, bea_email)
        assert len(bea_apps) == 1, f"Bea: expected 1 app, got {len(bea_apps)}"
        bea_pos_ids = {a.position_id for a in bea_apps}
        assert bea_pos_ids == {da_id}, f"Bea's positions: {bea_pos_ids}"
        for a in bea_apps:
            assert a.source == "email"
            assert a.referrer is None
            assert a.stage == "scored"
            assert a.scoring_status == "done"
            evts = _stage_events(engine, a.id)
            assert [(e.from_stage, e.to_stage, e.by_user_id) for e in evts] == [
                (None, "new", None),
                ("new", "scored", None),
            ], f"Bea event mismatch for position {a.position_id}: {evts}"

        # Cy: candidate exists, no applications
        cy_cand = _candidate_for_email(engine, cy_email)
        assert cy_cand is not None, "Cy must be stored as a candidate"
        assert _applications_for_email(engine, cy_email) == [], (
            "Cy must have no applications"
        )

        # Di: candidate exists, no applications
        di_cand = _candidate_for_email(engine, di_email)
        assert di_cand is not None, "Di must be stored as a candidate"
        assert _applications_for_email(engine, di_email) == [], (
            "Di must have no applications"
        )

        # Ed: no candidate (no attachment)
        assert _candidate_for_email(engine, ed_email) is None, (
            "Ed must NOT be a candidate"
        )

        # FakeServer.seen == {'1','2','3','4'}, uid 5 stays unseen
        assert fake_server.seen == {"1", "2", "3", "4"}, (
            f"FakeServer.seen: {fake_server.seen}"
        )

        # FakeClient: exactly 6 calls (triage, score, highlights for each application)
        assert len(fake_client.calls) == 6, (
            f"FakeClient received {len(fake_client.calls)} calls, expected 6"
        )

        # Log checks
        log_text = caplog.text
        assert "no position matched" in log_text, (
            "Must log 'no position matched' (uid 3)"
        )
        # Verify uid 3 is mentioned in the no-match log
        assert "3" in log_text
        assert "is closed" in log_text, "Must log 'is closed' (uid 4, Product designer)"
        assert str(pd_id) in log_text, f"Must log closed position id {pd_id}"
