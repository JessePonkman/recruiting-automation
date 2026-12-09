import hashlib
import imaplib
import io
import ssl
import uuid
import zipfile
from email.message import EmailMessage
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_scoring import GOOD_HIGHLIGHTS, GOOD_SCORES, TRIAGE_PASS, FakeClient

from app.email_ingest import ImapMailbox, MailItem, ingest_email, main
from app.llm import structured as llm_structured
from app.models import Application, Candidate, Position, StageEvent

FIXTURES = Path(__file__).parent / "fixtures"


def unique_pdf() -> bytes:
    return b"%PDF-1.4\n" + uuid.uuid4().hex.encode() + b"\n%%EOF\n"


def unique_email() -> str:
    return f"cand-{uuid.uuid4().hex[:10]}@example.com"


def make_docx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", f"<w:document>{uuid.uuid4().hex}</w:document>")
    return buf.getvalue()


def make_mail(
    uid: str, from_header: str, attachments=(), *, subject="My CV", headers=None
) -> MailItem:
    msg = EmailMessage()
    msg["From"] = from_header
    msg["Subject"] = subject
    for name, value in (headers or {}).items():
        msg[name] = value
    msg.set_content("Please find my CV attached.")
    for filename, data in attachments:
        msg.add_attachment(
            data, maintype="application", subtype="octet-stream", filename=filename
        )
    return MailItem(uid=uid, raw=msg.as_bytes())


class FakeMailbox:
    """Stands in for ImapMailbox: unread() yields unread items, mark_read records the uid."""

    def __init__(self, items):
        self.items = items
        self.read: list[str] = []

    def unread(self):
        for item in self.items:
            if item.uid not in self.read:
                yield item

    def mark_read(self, uid: str) -> None:
        self.read.append(uid)


class FakeStorage:
    """Stands in for the S3 adapter; only put() is used by store_cv."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.fail_next = False

    def put(self, key, data, content_type):
        if self.fail_next:
            self.fail_next = False
            raise OSError("blob store unavailable")
        self.objects[key] = data

    def get(self, key):
        return self.objects[key]


@pytest.fixture
def storage():
    return FakeStorage()


def candidates_by_email(engine, email: str) -> list[Candidate]:
    with Session(engine) as db:
        return list(db.scalars(select(Candidate).where(Candidate.email == email)))


def run_ingest(engine, storage, mailbox):
    with Session(engine) as db:
        ingest_email(db, storage, mailbox)


def test_valid_pdf_creates_candidate_and_marks_read(migrated_engine, storage):
    email = unique_email()
    pdf = unique_pdf()
    mailbox = FakeMailbox([make_mail("1", f"Jane Doe <{email}>", [("cv.pdf", pdf)])])

    run_ingest(migrated_engine, storage, mailbox)

    (candidate,) = candidates_by_email(migrated_engine, email)
    assert candidate.full_name == "Jane Doe"
    assert candidate.cv_sha256 == hashlib.sha256(pdf).hexdigest()
    assert storage.objects[f"cv/{candidate.cv_sha256}.pdf"] == pdf
    assert mailbox.read == ["1"]


def test_valid_docx_creates_candidate(migrated_engine, storage):
    email = unique_email()
    docx = make_docx()
    mailbox = FakeMailbox([make_mail("1", f"Sam Lee <{email}>", [("cv.docx", docx)])])

    run_ingest(migrated_engine, storage, mailbox)

    (candidate,) = candidates_by_email(migrated_engine, email)
    assert candidate.cv_sha256 == hashlib.sha256(docx).hexdigest()
    assert mailbox.read == ["1"]


def test_duplicate_is_logged_skipped_and_marked_read(migrated_engine, storage, caplog):
    email = unique_email()
    pdf = unique_pdf()
    first = FakeMailbox([make_mail("1", f"Jane Doe <{email}>", [("cv.pdf", pdf)])])
    run_ingest(migrated_engine, storage, first)
    again = FakeMailbox([make_mail("2", f"Jane Doe <{email}>", [("cv.pdf", pdf)])])

    with caplog.at_level("INFO"):
        run_ingest(migrated_engine, storage, again)

    assert len(candidates_by_email(migrated_engine, email)) == 1
    assert again.read == ["2"]
    assert "duplicate" in caplog.text.lower()


def test_message_without_attachment_is_skipped_and_left_unread(
    migrated_engine, storage, caplog
):
    email = unique_email()
    mailbox = FakeMailbox([make_mail("1", f"Jane Doe <{email}>")])

    with caplog.at_level("INFO"):
        run_ingest(migrated_engine, storage, mailbox)

    assert candidates_by_email(migrated_engine, email) == []
    assert mailbox.read == []
    assert "left unread" in caplog.text


def test_inline_pdf_that_is_not_an_attachment_is_ignored(migrated_engine, storage):
    email = unique_email()
    msg = EmailMessage()
    msg["From"] = f"Jane Doe <{email}>"
    msg.set_content("Please see below.")
    msg.add_related(unique_pdf(), maintype="application", subtype="pdf", cid="<cv1>")
    mailbox = FakeMailbox([MailItem(uid="1", raw=msg.as_bytes())])

    run_ingest(migrated_engine, storage, mailbox)

    assert candidates_by_email(migrated_engine, email) == []
    assert mailbox.read == []


def test_unsupported_attachment_is_skipped_and_loop_continues(migrated_engine, storage):
    bad_email = unique_email()
    good_email = unique_email()
    mailbox = FakeMailbox(
        [
            make_mail("1", f"Notes <{bad_email}>", [("notes.txt", b"just some text")]),
            make_mail("2", f"Jane Doe <{good_email}>", [("cv.pdf", unique_pdf())]),
        ]
    )

    run_ingest(migrated_engine, storage, mailbox)

    assert candidates_by_email(migrated_engine, bad_email) == []
    assert len(candidates_by_email(migrated_engine, good_email)) == 1
    assert mailbox.read == ["2"]


def test_storage_failure_leaves_message_unread_and_is_retried(migrated_engine, storage):
    failing_email = unique_email()
    other_email = unique_email()
    mailbox = FakeMailbox(
        [
            make_mail("1", f"Jane Doe <{failing_email}>", [("cv.pdf", unique_pdf())]),
            make_mail("2", f"Max Roe <{other_email}>", [("cv.pdf", unique_pdf())]),
        ]
    )
    storage.fail_next = True

    run_ingest(migrated_engine, storage, mailbox)

    assert candidates_by_email(migrated_engine, failing_email) == []
    assert len(candidates_by_email(migrated_engine, other_email)) == 1
    assert mailbox.read == ["2"]

    run_ingest(migrated_engine, storage, mailbox)

    assert len(candidates_by_email(migrated_engine, failing_email)) == 1
    assert mailbox.read == ["2", "1"]


class FakeServer:
    """Fake imaplib.IMAP4_SSL: records every call, serves messages from a dict. No network."""

    def __init__(self):
        self.messages: dict[str, bytes] = {}
        self.seen: set[str] = set()
        self.hosts: list[str] = []
        self.logins: list[tuple[str, str]] = []
        self.folders: list[str] = []
        self.fetch_specs: list[str] = []
        self.store_calls: list[tuple] = []
        self.connect_failures = 0
        self.ssl_contexts: list = []
        self.vanished: set[str] = set()

    def connect(self, host, ssl_context=None):
        self.hosts.append(host)
        self.ssl_contexts.append(ssl_context)
        if self.connect_failures:
            self.connect_failures -= 1
            raise OSError("connection refused")
        return FakeConnection(self)


class FakeConnection:
    def __init__(self, server: FakeServer):
        self.server = server

    def login(self, user, password):
        self.server.logins.append((user, password))
        return ("OK", [b"logged in"])

    def select(self, folder):
        self.server.folders.append(folder)
        return ("OK", [b"1"])

    def uid(self, command, *args):
        s = self.server
        if command == "SEARCH":
            unseen = [u for u in s.messages if u not in s.seen]
            return ("OK", [" ".join(unseen).encode()])
        if command == "FETCH":
            uid, spec = args
            s.fetch_specs.append(spec)
            if uid in s.vanished:
                return ("OK", [None])
            return (
                "OK",
                [(f"{uid} (UID {uid} BODY[] {{1}}".encode(), s.messages[uid])],
            )
        if command == "STORE":
            s.store_calls.append(args)
            s.seen.add(args[0])
            return ("OK", [b"stored"])
        raise AssertionError(f"unexpected IMAP command {command}")

    def logout(self):
        return ("BYE", [b"bye"])


@pytest.fixture
def imap(monkeypatch):
    server = FakeServer()
    monkeypatch.setattr(imaplib, "IMAP4_SSL", server.connect)
    return server


def test_imap_mailbox_reads_without_marking_seen_and_marks_on_request(imap):
    imap.messages["7"] = make_mail("7", "Jane <jane@example.com>").raw
    box = ImapMailbox("imap.example.test", "hr-user", "app-password", "INBOX")

    with box:
        items = list(box.unread())
        box.mark_read("7")

    assert [(i.uid, i.raw) for i in items] == [("7", imap.messages["7"])]
    assert imap.hosts == ["imap.example.test"]
    assert imap.logins == [("hr-user", "app-password")]
    assert imap.folders == ["INBOX"]
    assert imap.fetch_specs == ["(BODY.PEEK[])"]
    assert imap.store_calls == [("7", "+FLAGS", "\\Seen")]


def test_imap_mailbox_verifies_the_server_certificate(imap):
    with ImapMailbox("imap.example.test", "hr-user", "app-password", "INBOX"):
        pass

    [ctx] = imap.ssl_contexts
    assert (
        ctx is not None and ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    )


def set_imap_env(monkeypatch, folder=None):
    monkeypatch.setenv("IMAP_HOST", "imap.example.test")
    monkeypatch.setenv("IMAP_USER", "hr-user")
    monkeypatch.setenv("IMAP_PASSWORD", "env-only-password")
    if folder:
        monkeypatch.setenv("IMAP_FOLDER", folder)


def test_worker_once_reads_credentials_from_env_and_ingests(
    migrated_engine, storage, imap, monkeypatch
):
    set_imap_env(monkeypatch, folder="Recruiting")
    email = unique_email()
    imap.messages["1"] = make_mail(
        "1", f"Jane Doe <{email}>", [("cv.pdf", unique_pdf())]
    ).raw

    code = main(
        ["--once"],
        session_factory=lambda: Session(migrated_engine),
        storage=storage,
    )

    assert code == 0
    assert imap.logins == [("hr-user", "env-only-password")]
    assert imap.folders == ["Recruiting"]
    assert len(candidates_by_email(migrated_engine, email)) == 1
    assert imap.seen == {"1"}


def test_worker_once_exits_nonzero_when_poll_fails(
    migrated_engine, storage, imap, monkeypatch
):
    set_imap_env(monkeypatch)
    imap.connect_failures = 1

    code = main(
        ["--once"],
        session_factory=lambda: Session(migrated_engine),
        storage=storage,
    )

    assert code == 1


def test_worker_refuses_to_start_without_credentials(
    migrated_engine, storage, imap, monkeypatch, capsys
):
    for name in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)

    code = main(
        ["--once"],
        session_factory=lambda: Session(migrated_engine),
        storage=storage,
    )

    assert code != 0
    assert imap.hosts == []
    assert "IMAP" in capsys.readouterr().err


def test_worker_loop_survives_connection_error_between_polls(
    migrated_engine, storage, imap, monkeypatch
):
    set_imap_env(monkeypatch)
    email = unique_email()
    imap.messages["1"] = make_mail(
        "1", f"Jane Doe <{email}>", [("cv.pdf", unique_pdf())]
    ).raw
    imap.connect_failures = 1

    class StopLoop(Exception):
        pass

    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise StopLoop

    with pytest.raises(StopLoop):
        main(
            ["--every", "5"],
            session_factory=lambda: Session(migrated_engine),
            storage=storage,
            sleep=fake_sleep,
        )

    assert sleeps == [5, 5]
    assert len(imap.hosts) == 2
    assert len(candidates_by_email(migrated_engine, email)) == 1


def test_message_vanishing_between_search_and_fetch_is_skipped(imap, caplog):
    imap.messages["7"] = make_mail("7", "Gone <gone@example.com>").raw
    imap.messages["8"] = make_mail("8", "Jane <jane@example.com>").raw
    imap.vanished.add("7")
    box = ImapMailbox("imap.example.test", "hr-user", "app-password", "INBOX")

    with caplog.at_level("WARNING"), box:
        items = list(box.unread())

    assert [i.uid for i in items] == ["8"]
    assert "7" in caplog.text


def test_ingest_over_imap_stores_the_present_message_and_marks_only_it_read(
    migrated_engine, storage, imap
):
    gone, here = unique_email(), unique_email()
    imap.messages["7"] = make_mail(
        "7", f"Gone <{gone}>", [("cv.pdf", unique_pdf())]
    ).raw
    imap.messages["8"] = make_mail(
        "8", f"Jane <{here}>", [("cv.pdf", unique_pdf())]
    ).raw
    imap.vanished.add("7")
    box = ImapMailbox("imap.example.test", "hr-user", "app-password", "INBOX")

    with box:
        run_ingest(migrated_engine, storage, box)

    assert len(candidates_by_email(migrated_engine, here)) == 1
    assert candidates_by_email(migrated_engine, gone) == []
    assert imap.seen == {"8"}


@pytest.fixture
def mail_engine(empty_database, alembic_cfg):
    """Own database per test so drain cannot claim leftover pending rows."""
    command.upgrade(alembic_cfg(empty_database), "head")
    return empty_database


def sample_pdf() -> bytes:
    return (FIXTURES / "cv_sample.pdf").read_bytes()


def sample_docx() -> bytes:
    return (FIXTURES / "cv_sample.docx").read_bytes()


def add_position(engine, *, title="Backend engineer", status="open") -> int:
    with Session(engine) as db:
        position = Position(
            title=title,
            jd_text="Build reliable Python services with PostgreSQL.",
            values_profile="Takes ownership of incidents.",
            status=status,
            scoring_config={},
        )
        db.add(position)
        db.commit()
        return position.id


def plus(position_id: int) -> str:
    return f"jobs+{position_id}@company.test"


def applications_for(engine, email: str) -> list[Application]:
    with Session(engine) as db:
        candidate_ids = select(Candidate.id).where(Candidate.email == email)
        return list(
            db.scalars(
                select(Application)
                .where(Application.candidate_id.in_(candidate_ids))
                .order_by(Application.id)
            )
        )


def stage_events(engine, application_id: int) -> list[StageEvent]:
    with Session(engine) as db:
        return list(
            db.scalars(
                select(StageEvent)
                .where(StageEvent.application_id == application_id)
                .order_by(StageEvent.id)
            )
        )


def script_llm(monkeypatch, *payloads):
    """Run the real structured() path with a FakeClient, never a network client."""
    fake = FakeClient(*payloads)

    def wrapped(prompt, system, schema, model=None, client=None):
        return llm_structured(
            prompt, system, schema, model=model, client=client or fake
        )

    monkeypatch.setattr("app.scoring.structured", wrapped)
    monkeypatch.setattr("app.highlights.structured", wrapped)
    monkeypatch.setattr("app.triage.structured", wrapped)
    return fake


def forbid_llm(monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("LLM should not be called")

    monkeypatch.setattr("app.scoring.structured", boom)
    monkeypatch.setattr("app.highlights.structured", boom)
    monkeypatch.setattr("app.triage.structured", boom)
    monkeypatch.setattr("app.llm.structured", boom)


def test_subject_token_alone_does_not_open_an_application(
    mail_engine, storage, monkeypatch
):
    forbid_llm(monkeypatch)
    email = unique_email()
    position_id = add_position(mail_engine)
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Jane Doe <{email}>",
                [("cv.pdf", unique_pdf())],
                subject=f"CV [POS-{position_id}]",
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert len(candidates_by_email(mail_engine, email)) == 1
    assert applications_for(mail_engine, email) == []
    assert mailbox.read == ["1"]


def test_subject_no_match_stores_candidate_only(mail_engine, storage, monkeypatch):
    forbid_llm(monkeypatch)
    email = unique_email()
    mailbox = FakeMailbox(
        [make_mail("1", f"Jane Doe <{email}>", [("cv.pdf", unique_pdf())])]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert len(candidates_by_email(mail_engine, email)) == 1
    assert applications_for(mail_engine, email) == []
    assert mailbox.read == ["1"]


def test_two_attachments_open_one_application(
    mail_engine, storage, monkeypatch, caplog
):
    script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email = unique_email()
    add_position(mail_engine, title="Backend engineer")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada Lovelace <{email}>",
                [("cv.pdf", sample_pdf()), ("cv.docx", sample_docx())],
                subject="CV Backend engineer",
            )
        ]
    )

    with caplog.at_level("INFO"):
        run_ingest(mail_engine, storage, mailbox)

    assert len(candidates_by_email(mail_engine, email)) == 1
    apps = applications_for(mail_engine, email)
    assert len(apps) == 1
    assert apps[0].source == "email"
    assert "already exists" not in caplog.text
    assert mailbox.read == ["1"]


def test_open_position_is_scored_by_the_existing_drain(
    mail_engine, storage, monkeypatch
):
    fake = script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email = unique_email()
    position_id = add_position(mail_engine, title="Backend engineer")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada Lovelace <{email}>",
                [("cv.pdf", sample_pdf())],
                subject="CV Backend engineer",
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    apps = applications_for(mail_engine, email)
    assert len(apps) == 1
    app = apps[0]
    assert app.position_id == position_id
    assert app.source == "email"
    assert app.referrer is None
    assert app.scoring_status == "done"
    assert app.stage == "scored"
    assert app.score_hard == 72
    assert app.highlights is not None
    events = stage_events(mail_engine, app.id)
    assert [
        (event.from_stage, event.to_stage, event.by_user_id) for event in events
    ] == [
        (None, "new", None),
        ("new", "scored", None),
    ]
    assert len(fake.calls) == 3
    assert mailbox.read == ["1"]


def test_closed_position_is_logged_and_marked_read(
    mail_engine, storage, caplog, monkeypatch
):
    forbid_llm(monkeypatch)
    email = unique_email()
    position_id = add_position(mail_engine, title="Backend engineer", status="closed")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Jane Doe <{email}>",
                [("cv.pdf", unique_pdf())],
                subject="CV Backend engineer",
            )
        ]
    )

    with caplog.at_level("INFO"):
        run_ingest(mail_engine, storage, mailbox)

    assert len(candidates_by_email(mail_engine, email)) == 1
    assert applications_for(mail_engine, email) == []
    assert mailbox.read == ["1"]
    assert "is closed" in caplog.text
    assert str(position_id) in caplog.text


def test_no_usable_cv_attachment_left_unread(mail_engine, storage, monkeypatch):
    forbid_llm(monkeypatch)
    bare = unique_email()
    noted = unique_email()
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Jane Doe <{bare}>",
                headers={"To": "jobs+12@company.test"},
            ),
            make_mail(
                "2",
                f"Notes <{noted}>",
                [("notes.txt", b"just some text")],
                headers={"Delivered-To": "jobs+12@company.test"},
            ),
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert candidates_by_email(mail_engine, bare) == []
    assert candidates_by_email(mail_engine, noted) == []
    assert applications_for(mail_engine, bare) == []
    assert mailbox.read == []


def test_existing_application_is_logged_and_the_poll_continues(
    mail_engine, storage, caplog, monkeypatch
):
    forbid_llm(monkeypatch)
    email = unique_email()
    pdf = unique_pdf()
    run_ingest(
        mail_engine,
        storage,
        FakeMailbox([make_mail("1", f"Jane Doe <{email}>", [("cv.pdf", pdf)])]),
    )
    position_id = add_position(mail_engine, title="Backend engineer")
    (candidate,) = candidates_by_email(mail_engine, email)
    with Session(mail_engine) as db:
        db.add(
            Application(
                candidate_id=candidate.id,
                position_id=position_id,
                source="email",
                referrer=None,
                stage="scored",
                scoring_status="done",
            )
        )
        db.commit()
    other = unique_email()
    mailbox = FakeMailbox(
        [
            make_mail(
                "9",
                f"Jane Doe <{email}>",
                [("cv.pdf", pdf)],
                subject="CV Backend engineer",
            ),
            make_mail("10", f"Max Roe <{other}>", [("cv.pdf", unique_pdf())]),
        ]
    )

    with caplog.at_level("INFO"):
        run_ingest(mail_engine, storage, mailbox)

    assert "already exists" in caplog.text
    assert mailbox.read == ["9", "10"]
    assert len(applications_for(mail_engine, email)) == 1
    assert len(candidates_by_email(mail_engine, other)) == 1


def test_duplicate_candidate_can_apply_to_another_open_position(
    mail_engine, storage, monkeypatch
):
    script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email = unique_email()
    pdf = sample_pdf()
    run_ingest(
        mail_engine,
        storage,
        FakeMailbox([make_mail("1", f"Jane Doe <{email}>", [("cv.pdf", pdf)])]),
    )
    position_id = add_position(mail_engine, title="Backend engineer")
    mailbox = FakeMailbox(
        [
            make_mail(
                "2",
                f"Jane Doe <{email}>",
                [("cv.pdf", pdf)],
                subject="CV Backend engineer",
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert len(candidates_by_email(mail_engine, email)) == 1
    apps = applications_for(mail_engine, email)
    assert len(apps) == 1
    assert apps[0].position_id == position_id
    assert apps[0].source == "email"
    assert apps[0].referrer is None
    assert apps[0].scoring_status == "done"
    assert mailbox.read == ["2"]


def test_subject_no_match_does_not_score_pending_applications(
    mail_engine, storage, monkeypatch
):
    forbid_llm(monkeypatch)
    email = unique_email()
    run_ingest(
        mail_engine,
        storage,
        FakeMailbox(
            [make_mail("1", f"Jane Doe <{email}>", [("cv.pdf", unique_pdf())])]
        ),
    )
    position_id = add_position(mail_engine)
    (candidate,) = candidates_by_email(mail_engine, email)
    with Session(mail_engine) as db:
        application = Application(
            candidate_id=candidate.id,
            position_id=position_id,
            source="manual",
            referrer=None,
            stage="new",
            scoring_status="pending",
        )
        db.add(application)
        db.commit()
        application_id = application.id
    mailbox = FakeMailbox(
        [make_mail("2", f"Jane Doe <{email}>", [("other.pdf", unique_pdf())])]
    )

    run_ingest(mail_engine, storage, mailbox)

    with Session(mail_engine) as db:
        saved = db.get(Application, application_id)
    assert saved.scoring_status == "pending"
    assert saved.stage == "new"
    assert mailbox.read == ["2"]


def _pending_application(engine, candidate_id: int, position_id: int) -> int:
    with Session(engine) as db:
        application = Application(
            candidate_id=candidate_id,
            position_id=position_id,
            source="manual",
            referrer=None,
            stage="new",
            scoring_status="pending",
        )
        db.add(application)
        db.commit()
        return application.id


def _scoring(engine, application_id: int) -> tuple[str, str]:
    with Session(engine) as db:
        application = db.get(Application, application_id)
        return application.scoring_status, application.stage


def test_closed_position_does_not_drain_other_pending_work(
    mail_engine, storage, monkeypatch
):
    forbid_llm(monkeypatch)
    holder = unique_email()
    run_ingest(
        mail_engine,
        storage,
        FakeMailbox([make_mail("1", f"Ada <{holder}>", [("cv.pdf", unique_pdf())])]),
    )
    # Open position has a different title so the incoming mail does not match it.
    open_id = add_position(mail_engine, title="Data analyst")
    (candidate,) = candidates_by_email(mail_engine, holder)
    pending_id = _pending_application(mail_engine, candidate.id, open_id)
    add_position(mail_engine, title="Backend engineer", status="closed")
    stranger = unique_email()
    mailbox = FakeMailbox(
        [
            make_mail(
                "2",
                f"Bea <{stranger}>",
                [("cv.pdf", unique_pdf())],
                subject="CV Backend engineer",
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert _scoring(mail_engine, pending_id) == ("pending", "new")
    assert applications_for(mail_engine, stranger) == []
    assert mailbox.read == ["2"]


def test_duplicate_application_does_not_drain_other_pending_work(
    mail_engine, storage, monkeypatch
):
    forbid_llm(monkeypatch)
    first = unique_email()
    pdf = unique_pdf()
    run_ingest(
        mail_engine,
        storage,
        FakeMailbox([make_mail("1", f"Ada <{first}>", [("cv.pdf", pdf)])]),
    )
    position_id = add_position(mail_engine, title="Backend engineer")
    (candidate,) = candidates_by_email(mail_engine, first)
    with Session(mail_engine) as db:
        db.add(
            Application(
                candidate_id=candidate.id,
                position_id=position_id,
                source="email",
                referrer=None,
                stage="scored",
                scoring_status="done",
            )
        )
        db.commit()
    other = unique_email()
    run_ingest(
        mail_engine,
        storage,
        FakeMailbox([make_mail("2", f"Bea <{other}>", [("cv.pdf", unique_pdf())])]),
    )
    (other_candidate,) = candidates_by_email(mail_engine, other)
    # Different title so the incoming mail does not match and drain is not triggered.
    other_position = add_position(mail_engine, title="Data analyst")
    pending_id = _pending_application(mail_engine, other_candidate.id, other_position)
    mailbox = FakeMailbox(
        [
            make_mail(
                "3",
                f"Ada <{first}>",
                [("cv.pdf", pdf)],
                subject="CV Backend engineer",
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert _scoring(mail_engine, pending_id) == ("pending", "new")
    assert len(applications_for(mail_engine, first)) == 1
    assert mailbox.read == ["3"]


def test_unusable_message_does_not_drain_pending_work(
    mail_engine, storage, monkeypatch
):
    forbid_llm(monkeypatch)
    holder = unique_email()
    run_ingest(
        mail_engine,
        storage,
        FakeMailbox([make_mail("1", f"Ada <{holder}>", [("cv.pdf", unique_pdf())])]),
    )
    position_id = add_position(mail_engine)
    (candidate,) = candidates_by_email(mail_engine, holder)
    pending_id = _pending_application(mail_engine, candidate.id, position_id)
    mailbox = FakeMailbox(
        [make_mail("2", f"Bea <{unique_email()}>", headers={"To": plus(position_id)})]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert _scoring(mail_engine, pending_id) == ("pending", "new")
    assert mailbox.read == []


# ---------------------------------------------------------------------------
# Step 1: subject match opens and scores an application
# ---------------------------------------------------------------------------


def test_subject_match_opens_and_scores_application(mail_engine, storage, monkeypatch):
    """An unread mail with a matching subject and usable PDF → application opened, drained, scored."""
    fake = script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email = unique_email()
    position_id = add_position(mail_engine, title="Backend engineer")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada Lovelace <{email}>",
                [("cv.pdf", sample_pdf())],
                subject="CV - Backend engineer",
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    apps = applications_for(mail_engine, email)
    assert len(apps) == 1
    app = apps[0]
    assert app.position_id == position_id
    assert app.source == "email"
    assert app.referrer is None
    assert app.stage == "scored"
    assert app.scoring_status == "done"
    events = stage_events(mail_engine, app.id)
    assert [(e.from_stage, e.to_stage, e.by_user_id) for e in events] == [
        (None, "new", None),
        ("new", "scored", None),
    ]
    assert len(fake.calls) == 3
    assert mailbox.read == ["1"]


# ---------------------------------------------------------------------------
# Step 2: matching rules
# ---------------------------------------------------------------------------


def test_subject_match_case_insensitive(mail_engine, storage, monkeypatch):
    """Subject is casefolded: 'cv - BACKEND ENGINEER' matches 'Backend engineer'."""
    script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email = unique_email()
    add_position(mail_engine, title="Backend engineer")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada <{email}>",
                [("cv.pdf", sample_pdf())],
                subject="cv - BACKEND ENGINEER",
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert len(applications_for(mail_engine, email)) == 1
    assert mailbox.read == ["1"]


def test_subject_match_collapsed_whitespace(mail_engine, storage, monkeypatch):
    """Repeated whitespace in subject and title is collapsed before matching."""
    script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email = unique_email()
    add_position(mail_engine, title="Backend engineer")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada <{email}>",
                [("cv.pdf", sample_pdf())],
                subject="cv   -  BACKEND   ENGINEER",
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert len(applications_for(mail_engine, email)) == 1
    assert mailbox.read == ["1"]


def test_subject_re_prefix_matches(mail_engine, storage, monkeypatch):
    """'Re: Backend engineer' matches 'Backend engineer'."""
    script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email = unique_email()
    add_position(mail_engine, title="Backend engineer")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada <{email}>",
                [("cv.pdf", sample_pdf())],
                subject="Re: Backend engineer",
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert len(applications_for(mail_engine, email)) == 1


def test_subject_whole_word_no_partial_match(mail_engine, storage, monkeypatch):
    """'Backend engineering lead' does NOT match; 'Re: Backend engineer' does."""
    script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email_no = unique_email()
    email_yes = unique_email()
    add_position(mail_engine, title="Backend engineer")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"No <{email_no}>",
                [("cv.pdf", unique_pdf())],
                subject="Backend engineering lead",
            ),
            make_mail(
                "2",
                f"Yes <{email_yes}>",
                [("cv.pdf", sample_pdf())],
                subject="Re: Backend engineer",
            ),
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert applications_for(mail_engine, email_no) == []
    assert len(applications_for(mail_engine, email_yes)) == 1
    assert "1" in mailbox.read  # candidate stored (no match) → still marked read
    assert "2" in mailbox.read


def test_subject_missing_or_empty_logs_no_match(
    mail_engine, storage, monkeypatch, caplog
):
    """Missing Subject and empty Subject both match nothing and log 'no position matched'."""
    forbid_llm(monkeypatch)
    email_missing = unique_email()
    email_empty = unique_email()
    add_position(mail_engine, title="Backend engineer")

    # Build a mail without any Subject header
    msg_no_subj = EmailMessage()
    msg_no_subj["From"] = f"Alice <{email_missing}>"
    msg_no_subj.set_content("Please find my CV attached.")
    msg_no_subj.add_attachment(
        unique_pdf(),
        maintype="application",
        subtype="octet-stream",
        filename="cv.pdf",
    )
    item_no_subj = MailItem(uid="1", raw=msg_no_subj.as_bytes())

    mailbox = FakeMailbox(
        [
            item_no_subj,
            make_mail(
                "2",
                f"Bob <{email_empty}>",
                [("cv.pdf", unique_pdf())],
                subject="",
            ),
        ]
    )

    with caplog.at_level("INFO"):
        run_ingest(mail_engine, storage, mailbox)

    assert applications_for(mail_engine, email_missing) == []
    assert applications_for(mail_engine, email_empty) == []
    assert "no position matched" in caplog.text
    assert mailbox.read == ["1", "2"]


def test_subject_rfc2047_encoded_title_matches(mail_engine, storage, monkeypatch):
    """RFC 2047 encoded subject is decoded before matching."""
    from email.header import Header

    script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email = unique_email()
    add_position(mail_engine, title="Développeur Python")
    # Encode the subject as RFC 2047 (non-ASCII forces encoding)
    encoded_subject = str(Header("CV Développeur Python", "utf-8"))
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada <{email}>",
                [("cv.pdf", sample_pdf())],
                subject=encoded_subject,
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert len(applications_for(mail_engine, email)) == 1
    assert mailbox.read == ["1"]


def test_subject_accent_mismatch_no_match_logs(
    mail_engine, storage, monkeypatch, caplog
):
    """Accents are not folded: 'Ingeniero de datos' does not match 'Ingenieró de datos'."""
    forbid_llm(monkeypatch)
    email = unique_email()
    add_position(mail_engine, title="Ingenieró de datos")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada <{email}>",
                [("cv.pdf", unique_pdf())],
                subject="Ingeniero de datos",
            )
        ]
    )

    with caplog.at_level("INFO"):
        run_ingest(mail_engine, storage, mailbox)

    assert applications_for(mail_engine, email) == []
    assert "no position matched" in caplog.text
    assert mailbox.read == ["1"]


# ---------------------------------------------------------------------------
# Step 3: multiple matches
# ---------------------------------------------------------------------------


def test_subject_multiple_matches_opens_multiple_applications(
    mail_engine, storage, monkeypatch
):
    """Subject matching two position titles → two applications, both scored."""
    script_llm(
        monkeypatch,
        TRIAGE_PASS,
        GOOD_SCORES,
        GOOD_HIGHLIGHTS,
        TRIAGE_PASS,
        GOOD_SCORES,
        GOOD_HIGHLIGHTS,
    )
    email = unique_email()
    be_id = add_position(mail_engine, title="Backend engineer")
    da_id = add_position(mail_engine, title="Data analyst")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada <{email}>",
                [("cv.pdf", sample_pdf())],
                subject="Applying: Backend engineer / Data analyst",
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    apps = applications_for(mail_engine, email)
    assert len(apps) == 2
    position_ids = {app.position_id for app in apps}
    assert position_ids == {be_id, da_id}
    assert all(app.source == "email" for app in apps)
    assert all(app.referrer is None for app in apps)
    assert all(app.scoring_status == "done" for app in apps)
    assert all(app.stage == "scored" for app in apps)
    assert mailbox.read == ["1"]


def test_subject_nested_titles_both_match(mail_engine, storage, monkeypatch):
    """Subject 'CV Backend engineer' matches both 'Engineer' and 'Backend engineer'."""
    script_llm(
        monkeypatch,
        TRIAGE_PASS,
        GOOD_SCORES,
        GOOD_HIGHLIGHTS,
        TRIAGE_PASS,
        GOOD_SCORES,
        GOOD_HIGHLIGHTS,
    )
    email = unique_email()
    be_id = add_position(mail_engine, title="Backend engineer")
    eng_id = add_position(mail_engine, title="Engineer")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada <{email}>",
                [("cv.pdf", sample_pdf())],
                subject="CV Backend engineer",
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    apps = applications_for(mail_engine, email)
    assert len(apps) == 2
    assert {app.position_id for app in apps} == {be_id, eng_id}
    assert all(app.scoring_status == "done" for app in apps)
    assert mailbox.read == ["1"]


def test_subject_two_attachments_one_app_per_matched_position(
    mail_engine, storage, monkeypatch, caplog
):
    """Two CV attachments that resolve to the same candidate → one app per matched position."""
    script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email = unique_email()
    pdf = sample_pdf()
    add_position(mail_engine, title="Backend engineer")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada <{email}>",
                [("cv.pdf", pdf), ("cv_copy.pdf", pdf)],
                subject="CV - Backend engineer",
            )
        ]
    )

    with caplog.at_level("INFO"):
        run_ingest(mail_engine, storage, mailbox)

    apps = applications_for(mail_engine, email)
    assert len(apps) == 1
    assert "already exists" not in caplog.text
    assert mailbox.read == ["1"]


# ---------------------------------------------------------------------------
# Step 4: existing pair among several matches
# ---------------------------------------------------------------------------


def test_subject_existing_pair_logged_others_scored(
    mail_engine, storage, monkeypatch, caplog
):
    """Pre-existing application for one matched position is skipped; the other is scored."""
    script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email = unique_email()
    be_id = add_position(mail_engine, title="Backend engineer")
    da_id = add_position(mail_engine, title="Data analyst")

    # Seed Ada's candidate and a pre-existing application for Backend engineer
    run_ingest(
        mail_engine,
        storage,
        FakeMailbox([make_mail("0", f"Ada <{email}>", [("cv.pdf", sample_pdf())])]),
    )
    (cand,) = candidates_by_email(mail_engine, email)
    with Session(mail_engine) as db:
        db.add(
            Application(
                candidate_id=cand.id,
                position_id=be_id,
                source="email",
                referrer=None,
                stage="scored",
                scoring_status="done",
            )
        )
        db.commit()

    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada <{email}>",
                [("cv.pdf", sample_pdf())],
                subject="Backend engineer / Data analyst",
            )
        ]
    )

    with caplog.at_level("INFO"):
        run_ingest(mail_engine, storage, mailbox)

    apps = applications_for(mail_engine, email)
    # pre-existing + new one for Data analyst
    assert len(apps) == 2
    da_apps = [a for a in apps if a.position_id == da_id]
    assert len(da_apps) == 1
    assert da_apps[0].scoring_status == "done"
    assert "already exists" in caplog.text
    assert mailbox.read == ["1"]


def test_subject_all_pairs_exist_drain_not_called(
    mail_engine, storage, monkeypatch, caplog
):
    """All matched pairs pre-exist → 'already exists' logged, drain not called, pending stays."""
    forbid_llm(monkeypatch)
    email = unique_email()
    be_id = add_position(mail_engine, title="Backend engineer")
    da_id = add_position(mail_engine, title="Data analyst")

    # Seed Ada with apps for both positions
    run_ingest(
        mail_engine,
        storage,
        FakeMailbox([make_mail("0", f"Ada <{email}>", [("cv.pdf", unique_pdf())])]),
    )
    (cand,) = candidates_by_email(mail_engine, email)
    with Session(mail_engine) as db:
        for pid in (be_id, da_id):
            db.add(
                Application(
                    candidate_id=cand.id,
                    position_id=pid,
                    source="email",
                    referrer=None,
                    stage="scored",
                    scoring_status="done",
                )
            )
        db.commit()

    # Insert an unrelated pending application that drain must NOT touch
    other = unique_email()
    run_ingest(
        mail_engine,
        storage,
        FakeMailbox([make_mail("x", f"Bea <{other}>", [("cv.pdf", unique_pdf())])]),
    )
    (other_cand,) = candidates_by_email(mail_engine, other)
    pe_id = add_position(mail_engine, title="Platform engineer")
    pending_id = _pending_application(mail_engine, other_cand.id, pe_id)

    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada <{email}>",
                [("cv.pdf", unique_pdf())],
                subject="Backend engineer / Data analyst",
            )
        ]
    )

    with caplog.at_level("INFO"):
        run_ingest(mail_engine, storage, mailbox)

    assert _scoring(mail_engine, pending_id) == ("pending", "new")
    assert "already exists" in caplog.text
    assert mailbox.read == ["1"]


# ---------------------------------------------------------------------------
# Step 5: no open match
# ---------------------------------------------------------------------------


def test_subject_no_match_stores_candidate_logs_and_marks_read(
    mail_engine, storage, monkeypatch, caplog
):
    """Subject matches no position title → candidate stored, mail marked read, INFO logged."""
    forbid_llm(monkeypatch)
    email = unique_email()
    add_position(mail_engine, title="Backend engineer")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Jane <{email}>",
                [("cv.pdf", unique_pdf())],
                subject="Hello there, please consider my application",
            )
        ]
    )

    with caplog.at_level("INFO"):
        run_ingest(mail_engine, storage, mailbox)

    assert len(candidates_by_email(mail_engine, email)) == 1
    assert applications_for(mail_engine, email) == []
    assert "no position matched" in caplog.text
    assert "1" in caplog.text
    assert mailbox.read == ["1"]


def test_subject_no_match_does_not_drain_pending(
    mail_engine, storage, monkeypatch, caplog
):
    """No subject match → drain is not called; unrelated pending applications stay pending."""
    forbid_llm(monkeypatch)
    holder = unique_email()
    run_ingest(
        mail_engine,
        storage,
        FakeMailbox([make_mail("1", f"Ada <{holder}>", [("cv.pdf", unique_pdf())])]),
    )
    pos_id = add_position(mail_engine, title="Backend engineer")
    (cand,) = candidates_by_email(mail_engine, holder)
    pending_id = _pending_application(mail_engine, cand.id, pos_id)

    stranger = unique_email()
    mailbox = FakeMailbox(
        [
            make_mail(
                "2",
                f"Bea <{stranger}>",
                [("cv.pdf", unique_pdf())],
                subject="Hello there",
            )
        ]
    )

    with caplog.at_level("INFO"):
        run_ingest(mail_engine, storage, mailbox)

    assert _scoring(mail_engine, pending_id) == ("pending", "new")
    assert mailbox.read == ["2"]
    assert "no position matched" in caplog.text


# ---------------------------------------------------------------------------
# Step 6: closed positions
# ---------------------------------------------------------------------------


def test_subject_closed_position_no_app_logged(
    mail_engine, storage, monkeypatch, caplog
):
    """Subject matches only a closed position → no app, 'is closed' logged with the position id."""
    forbid_llm(monkeypatch)
    email = unique_email()
    pos_id = add_position(mail_engine, title="Backend engineer", status="closed")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Jane <{email}>",
                [("cv.pdf", unique_pdf())],
                subject="CV Backend engineer",
            )
        ]
    )

    with caplog.at_level("INFO"):
        run_ingest(mail_engine, storage, mailbox)

    assert len(candidates_by_email(mail_engine, email)) == 1
    assert applications_for(mail_engine, email) == []
    assert "is closed" in caplog.text
    assert str(pos_id) in caplog.text
    assert mailbox.read == ["1"]


def test_subject_open_and_closed_only_open_gets_app(mail_engine, storage, monkeypatch):
    """Subject matches open + closed position → only the open one gets an application."""
    script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email = unique_email()
    open_id = add_position(mail_engine, title="Backend engineer", status="open")
    add_position(mail_engine, title="Data analyst", status="closed")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada <{email}>",
                [("cv.pdf", sample_pdf())],
                subject="Backend engineer / Data analyst",
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    apps = applications_for(mail_engine, email)
    assert len(apps) == 1
    assert apps[0].position_id == open_id
    assert apps[0].scoring_status == "done"
    assert mailbox.read == ["1"]


# ---------------------------------------------------------------------------
# Step 7: plus-address rule removed
# ---------------------------------------------------------------------------


def test_plus_address_without_subject_match_stores_candidate_only(
    mail_engine, storage, monkeypatch
):
    """Plus-address alone (no title in subject) → only the candidate is stored; no application."""
    forbid_llm(monkeypatch)
    email = unique_email()
    position_id = add_position(mail_engine, title="Backend engineer")
    mailbox = FakeMailbox(
        [
            make_mail(
                "1",
                f"Ada <{email}>",
                [("cv.pdf", unique_pdf())],
                subject="Hello there",
                headers={"To": plus(position_id)},
            )
        ]
    )

    run_ingest(mail_engine, storage, mailbox)

    assert len(candidates_by_email(mail_engine, email)) == 1
    assert applications_for(mail_engine, email) == []
    assert mailbox.read == ["1"]


# ---------------------------------------------------------------------------
# Step 8: CLI path
# ---------------------------------------------------------------------------


def test_cli_subject_match_opens_and_scores_application(
    mail_engine, storage, imap, monkeypatch
):
    """main(['--once']) with a subject-matching mail creates and scores one application."""
    set_imap_env(monkeypatch)
    fake = script_llm(monkeypatch, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    email = unique_email()
    position_id = add_position(mail_engine, title="Backend engineer")
    imap.messages["1"] = make_mail(
        "1",
        f"Ada Lovelace <{email}>",
        [("cv.pdf", sample_pdf())],
        subject="CV - Backend engineer",
    ).raw

    code = main(
        ["--once"],
        session_factory=lambda: Session(mail_engine),
        storage=storage,
    )

    assert code == 0
    apps = applications_for(mail_engine, email)
    assert len(apps) == 1
    app = apps[0]
    assert app.position_id == position_id
    assert app.source == "email"
    assert app.referrer is None
    assert app.scoring_status == "done"
    assert app.stage == "scored"
    assert app.score_hard == 72
    assert app.highlights is not None
    events = stage_events(mail_engine, app.id)
    assert [(e.from_stage, e.to_stage, e.by_user_id) for e in events] == [
        (None, "new", None),
        ("new", "scored", None),
    ]
    assert imap.seen == {"1"}
    assert len(fake.calls) == 3


# ---------------------------------------------------------------------------
# Subject-decode fallback: undecodable charset
# ---------------------------------------------------------------------------


def test_undecodable_subject_stores_candidate_and_marks_read(
    mail_engine, storage, monkeypatch
):
    """Subject with an unknown charset is handled gracefully: candidate stored, mail marked read."""
    forbid_llm(monkeypatch)
    email = unique_email()
    # Inject a raw RFC 2047 encoded Subject with an unrecognised charset so
    # make_header raises LookupError.  _decode_subject must fall back to the
    # raw string rather than propagating the exception.
    msg = EmailMessage()
    msg["From"] = f"Jane <{email}>"
    msg["Subject"] = "=?x-unknown-charset?Q?CV_Application?="
    msg.set_content("my cv")
    msg.add_attachment(
        unique_pdf(),
        maintype="application",
        subtype="octet-stream",
        filename="cv.pdf",
    )
    mailbox = FakeMailbox([MailItem(uid="1", raw=msg.as_bytes())])

    run_ingest(mail_engine, storage, mailbox)

    assert len(candidates_by_email(mail_engine, email)) == 1
    assert mailbox.read == ["1"]
