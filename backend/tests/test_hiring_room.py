import socket
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest
import uvicorn
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_scoring import GOOD_HIGHLIGHTS, GOOD_SCORES, TRIAGE_PASS, FakeClient

from app.hiring_room import main
from app.hiring_room_mock import create_app
from app.models import Application, Candidate, Position, StageEvent

VACANCY = "vac-test"
PDF = (Path(__file__).parent / "fixtures" / "cv_sample.pdf").read_bytes()
CREDS = {
    "HIRING_ROOM_CLIENT_ID": "cid",
    "HIRING_ROOM_CLIENT_SECRET": "cs",
    "HIRING_ROOM_USERNAME": "user",
    "HIRING_ROOM_PASSWORD": "pw",
}


class MemoryStorage:
    def __init__(self):
        self.objects = {}

    def put(self, key, data, content_type):
        self.objects[key] = data

    def get(self, key):
        return self.objects[key]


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


@pytest.fixture
def client():
    return TestClient(create_app(vacancy_id=VACANCY))


@pytest.fixture
def mock_app():
    return create_app(vacancy_id=VACANCY)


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
def base_url(mock_app):
    with _live(mock_app) as url:
        yield url


@pytest.fixture
def engine(empty_database, alembic_cfg):
    """Own database per test: every postulant shares one CV hash, so only one insert fits."""
    command.upgrade(alembic_cfg(empty_database), "head")
    return empty_database


def _login(client, **overrides):
    body = {
        "client_id": "cid",
        "client_secret": "cs",
        "username": "user",
        "password": "pw",
    }
    body.update(overrides)
    return client.post("/authenticate/login/users", json=body)


def _rows(engine, model):
    with Session(engine) as db:
        return list(db.scalars(select(model).order_by(model.id)))


def _queued(engine) -> int:
    """A pending application whose CV blob is missing, so a stray drain marks it failed."""
    digest = uuid.uuid4().hex + uuid.uuid4().hex
    with Session(engine) as db:
        position = Position(
            title="Queued role",
            jd_text="Hold a row in the scoring queue.",
            values_profile="Stays pending unless this poll opens an application.",
            status="open",
            scoring_config={},
        )
        db.add(position)
        db.flush()
        candidate = Candidate(
            full_name="Queued",
            email=None,
            phone="",
            linkedin_url=None,
            cv_blob_key=f"cv/{digest}.pdf",
            cv_sha256=digest,
            cv_kind="raw",
            cv_uploaded_at=datetime.now(UTC),
        )
        db.add(candidate)
        db.flush()
        application = Application(
            candidate_id=candidate.id,
            position_id=position.id,
            source="manual",
            stage="new",
            scoring_status="pending",
        )
        db.add(application)
        db.commit()
        return application.id


def _status(engine, application_id) -> str:
    with Session(engine) as db:
        return db.get(Application, application_id).scoring_status


def _position(engine, status="open") -> int:
    with Session(engine) as db:
        position = Position(
            title="Backend engineer",
            jd_text="Build reliable Python services with PostgreSQL.",
            values_profile="Takes ownership of incidents.",
            status=status,
            scoring_config={},
        )
        db.add(position)
        db.commit()
        return position.id


def _silence_llm(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")


def run(monkeypatch, engine, base, positions="", client=None):
    _silence_llm(monkeypatch)
    monkeypatch.setenv("HIRING_ROOM_BASE_URL", base)
    for key, value in CREDS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("HIRING_ROOM_VACANCY_POSITIONS", positions)
    if client is None:
        client = FakeClient()
    storage = MemoryStorage()
    code = main(
        ["--once"],
        session_factory=lambda: Session(engine),
        storage=storage,
        client=client,
    )
    return code, storage, client


def test_login_accepts_any_non_empty_credentials_and_rejects_blanks(client):
    blank = _login(client, password="")
    assert blank.status_code == 400

    ok = _login(client)
    assert ok.status_code == 200
    body = ok.json()
    assert body["token"]
    assert body["tokenType"] == "Bearer"
    assert body["expiresIn"]
    assert body["refreshToken"]

    missing = client.get("/v0/postulants/byDay/", params={"day": "08-12-2026"})
    assert missing.status_code == 401
    denied = client.get(
        "/v0/postulants/byDay/", params={"day": "08-12-2026", "token": "nope"}
    )
    assert denied.status_code == 401


def test_by_day_mints_new_people_and_keeps_earlier_ids(client):
    token = _login(client).json()["token"]
    params = {"day": "08-12-2026", "token": token}
    first = client.get("/v0/postulants/byDay/", params=params)
    second = client.get("/v0/postulants/byDay/", params=params)

    assert first.status_code == 200
    assert second.status_code == 200
    body = first.json()
    assert body["totalPaginas"] == 1
    assert body["total"] == len(body["curriculums"])
    earlier = body["curriculums"]
    later = second.json()["curriculums"]
    assert len(earlier) >= 2
    assert {person["id"] for person in earlier} < {person["id"] for person in later}
    assert len({person["email"] for person in later}) == len(later)
    assert len({person["id"] for person in later}) == len(later)
    assert {person["vacanteId"] for person in later} == {VACANCY}
    assert all(person["nombre"] and person["apellido"] for person in later)


def test_profile_files_and_one_shared_pdf(client):
    token = _login(client).json()["token"]
    listed = client.get(
        "/v0/postulants/byDay/", params={"day": "08-12-2026", "token": token}
    ).json()["curriculums"]
    blobs = []
    for person in listed[:2]:
        profile = client.get(f"/v0/postulants/{person['id']}", params={"token": token})
        assert profile.status_code == 200
        body = profile.json()
        assert body["email"] == person["email"]
        assert body["nombre"] == person["nombre"]
        assert body["apellido"] == person["apellido"]
        assert body["telefonoCelular"] == person["telefonoCelular"]
        assert body["vacanteId"] == person["vacanteId"]
        if "redesSociales" in person:
            assert (
                body["redesSociales"]["linkedin"] == person["redesSociales"]["linkedin"]
            )
        files = client.get(
            f"/v0/postulants/{person['id']}/files", params={"token": token}
        )
        assert files.status_code == 200
        archivos = files.json()["archivos"]
        assert len(archivos) == 1
        downloaded = client.get(
            f"/v0/postulants/{person['id']}/file/{archivos[0]['idFile']}",
            params={"token": token},
        )
        assert downloaded.status_code == 200
        assert downloaded.content == PDF
        blobs.append(downloaded.content)
    assert blobs[0] == blobs[1]
    missing = client.get("/v0/postulants/does-not-exist", params={"token": token})
    assert missing.status_code == 404


def test_poll_stores_first_postulant_and_logs_later_duplicates(
    engine, base_url, mock_app, monkeypatch, caplog
):
    with caplog.at_level("INFO"):
        code, storage, client = run(monkeypatch, engine, base_url)
    assert code == 0
    minted = mock_app.state.minted
    assert len(minted) >= 2
    stored = _rows(engine, Candidate)
    assert [row.email for row in stored] == [minted[0]["email"]]
    assert stored[0].full_name == f"{minted[0]['nombre']} {minted[0]['apellido']}"
    assert stored[0].phone == minted[0]["telefonoCelular"]
    assert stored[0].linkedin_url == minted[0]["redesSociales"]["linkedin"]
    assert storage.objects[f"cv/{stored[0].cv_sha256}.pdf"] == PDF
    assert _rows(engine, Application) == []
    assert client.calls == []
    assert "duplicate" in caplog.text.lower()
    login = mock_app.state.logins[0]
    assert login["client_id"] == "cid"
    assert login["client_secret"] == "cs"
    assert login["username"] == "user"
    assert login["password"] == "pw"
    assert login["grand_type"] == "password"


def test_second_poll_of_the_same_ids_is_idempotent(
    engine, base_url, mock_app, monkeypatch, caplog
):
    code, _, _ = run(monkeypatch, engine, base_url)
    assert code == 0
    first = _rows(engine, Candidate)
    assert len(first) == 1
    seen = mock_app.state.minted[0]["id"]

    with caplog.at_level("INFO"):
        again, _, client = run(monkeypatch, engine, base_url)
    assert again == 0
    stored = _rows(engine, Candidate)
    assert [row.id for row in stored] == [row.id for row in first]
    assert stored[0].email == mock_app.state.minted[0]["email"]
    assert len(mock_app.state.pages) >= 2
    first_ids = {person["id"] for person in mock_app.state.pages[0]}
    assert seen in first_ids
    assert first_ids <= {person["id"] for person in mock_app.state.pages[-1]}
    assert "duplicate" in caplog.text.lower()
    assert client.calls == []


def test_open_position_creates_application_and_scores(
    engine, base_url, mock_app, monkeypatch
):
    position_id = _position(engine)
    scorer = FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    code, _, client = run(
        monkeypatch,
        engine,
        base_url,
        positions=f"{VACANCY}:{position_id}",
        client=scorer,
    )
    assert code == 0
    assert client is scorer
    stored = _rows(engine, Candidate)
    assert len(stored) == 1
    assert stored[0].email == mock_app.state.minted[0]["email"]
    apps = _rows(engine, Application)
    assert len(apps) == 1
    application = apps[0]
    assert application.candidate_id == stored[0].id
    assert application.position_id == position_id
    assert application.source == "job_posting"
    assert application.referrer is None
    assert application.stage == "scored"
    assert application.scoring_status == "done"
    assert application.score_hard == 72
    with Session(engine) as db:
        events = list(
            db.scalars(
                select(StageEvent).where(StageEvent.application_id == application.id)
            )
        )
        opened = [event for event in events if event.to_stage == "new"]
        assert len(opened) == 1
        assert opened[0].by_user_id is None
    assert len(scorer.calls) == 3


def _hiring_room_people(engine):
    return [row for row in _rows(engine, Candidate) if row.full_name != "Queued"]


def test_unknown_vacancy_stores_candidate_without_application(
    engine, base_url, monkeypatch, caplog
):
    queued = _queued(engine)
    scorer = FakeClient()
    with caplog.at_level("INFO"):
        code, _, client = run(
            monkeypatch, engine, base_url, positions="other-vac:1", client=scorer
        )
    assert code == 0
    people = _hiring_room_people(engine)
    assert len(people) == 1
    applied = {app.candidate_id for app in _rows(engine, Application)}
    assert people[0].id not in applied
    assert _status(engine, queued) == "pending"
    assert VACANCY in caplog.text
    assert "not mapped" in caplog.text
    assert client.calls == []


def test_closed_position_stores_candidate_without_application(
    engine, base_url, monkeypatch, caplog
):
    queued = _queued(engine)
    position_id = _position(engine, status="closed")
    scorer = FakeClient()
    with caplog.at_level("INFO"):
        code, _, client = run(
            monkeypatch,
            engine,
            base_url,
            positions=f"{VACANCY}:{position_id}",
            client=scorer,
        )
    assert code == 0
    people = _hiring_room_people(engine)
    assert len(people) == 1
    applied = {app.candidate_id for app in _rows(engine, Application)}
    assert people[0].id not in applied
    assert _status(engine, queued) == "pending"
    assert "closed" in caplog.text.lower()
    assert client.calls == []


def test_rejected_cv_is_skipped_and_does_not_score(engine, monkeypatch, caplog):
    queued = _queued(engine)
    app = create_app(vacancy_id=VACANCY, cv=b"not-a-cv")
    with _live(app) as base, caplog.at_level("INFO"):
        code, _, client = run(monkeypatch, engine, base)
    assert code == 0
    assert [row.full_name for row in _rows(engine, Candidate)] == ["Queued"]
    assert _status(engine, queued) == "pending"
    assert "skipped" in caplog.text.lower()
    assert client.calls == []


def test_failed_poll_is_logged_and_the_loop_retries(engine, monkeypatch, caplog):
    _silence_llm(monkeypatch)
    monkeypatch.setenv("HIRING_ROOM_BASE_URL", "http://127.0.0.1:1")
    for key, value in CREDS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("HIRING_ROOM_VACANCY_POSITIONS", "")
    storage = MemoryStorage()

    with caplog.at_level("ERROR"):
        code = main(
            ["--once"],
            session_factory=lambda: Session(engine),
            storage=storage,
            client=FakeClient(),
        )
    assert code == 1
    assert "poll failed" in caplog.text.lower()
    assert _rows(engine, Candidate) == []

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
            session_factory=lambda: Session(engine),
            storage=storage,
            client=FakeClient(),
            sleep=fake_sleep,
        )
    assert sleeps == [5, 5]
    assert _rows(engine, Candidate) == []


def test_missing_credentials_exits_without_touching_the_database(monkeypatch, capsys):
    _silence_llm(monkeypatch)
    for name in ("HIRING_ROOM_BASE_URL", *CREDS):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("HIRING_ROOM_VACANCY_POSITIONS", "")

    def factory():
        raise AssertionError("database")

    code = main(["--once"], session_factory=factory, storage=MemoryStorage())
    assert code != 0
    assert "HIRING_ROOM" in capsys.readouterr().err
