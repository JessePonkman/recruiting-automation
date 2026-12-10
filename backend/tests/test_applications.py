import secrets
import threading
import time
import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker
from test_scoring import (
    FIXTURES,
    GOOD_HIGHLIGHTS,
    GOOD_SCORES,
    TRIAGE_PASS,
    FakeClient,
    FakeStorage,
    text_only,
)
from test_scoring import reload as _reload_app

from app.auth import create_access_token
from app.db import get_db
from app.main import create_app
from app.models import Application, Candidate, Position, StageEvent, User
from app.routers.applications import get_scoring_job as _SCORING_JOB_DEP
from app.worker import drain as _drain

PIPELINE_STAGES = [
    "new",
    "scored",
    "below_threshold",
    "shortlisted",
    "interview",
    "offer",
    "hired",
]


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))


@pytest.fixture
def client(migrated_engine):
    def _get_db():
        with Session(migrated_engine) as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db] = _get_db
    # Noop override: existing tests must not reach the real database or LLM API
    # via background tasks; scoring is exercised only in the step 3-5 tests below.
    app.dependency_overrides[_SCORING_JOB_DEP] = lambda: lambda: None
    return TestClient(app)


@pytest.fixture
def hr(migrated_engine):
    with Session(migrated_engine) as session:
        user = User(
            email=f"hr-{uuid.uuid4().hex[:10]}@example.com", password_hash="unused"
        )
        session.add(user)
        session.commit()
        return {
            "headers": {"Authorization": f"Bearer {create_access_token(user.id)}"},
            "id": user.id,
            "email": user.email,
        }


def _candidate(engine) -> int:
    digest = uuid.uuid4().hex + uuid.uuid4().hex
    with Session(engine) as session:
        candidate = Candidate(
            full_name="Ada Lovelace",
            email=f"ada-{uuid.uuid4().hex[:10]}@example.com",
            phone="",
            linkedin_url=None,
            cv_blob_key=f"cv/{digest}.pdf",
            cv_sha256=digest,
            cv_kind="raw",
            cv_uploaded_at=datetime.now(UTC),
        )
        session.add(candidate)
        session.commit()
        return candidate.id


def _position(client, hr) -> int:
    body = {"title": "Backend engineer", "jd_text": "Ship small, tested services."}
    r = client.post("/api/positions", json=body, headers=hr["headers"])
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _apply(client, hr, candidate_id, position_id, **overrides):
    body = {
        "candidate_id": candidate_id,
        "position_id": position_id,
        "source": "manual",
    }
    body.update(overrides)
    return client.post("/api/applications", json=body, headers=hr["headers"])


def _created(client, hr, candidate_id, position_id, **overrides) -> dict:
    r = _apply(client, hr, candidate_id, position_id, **overrides)
    assert r.status_code == 201, r.text
    return r.json()


def _set_stage(engine, application_id, stage):
    """Stands in for the T13 scoring worker, which moves applications to scored and below_threshold."""
    with Session(engine) as session:
        session.get(Application, application_id).stage = stage
        session.commit()


def _events(engine, application_id):
    with Session(engine) as session:
        rows = session.scalars(
            select(StageEvent)
            .where(StageEvent.application_id == application_id)
            .order_by(StageEvent.id)
        ).all()
        return [(e.from_stage, e.to_stage, e.by_user_id, e.reason) for e in rows]


def _move(client, hr, application_id, to_stage, reason=None):
    body = {"to_stage": to_stage}
    if reason is not None:
        body["reason"] = reason
    return client.post(
        f"/api/applications/{application_id}/stage", json=body, headers=hr["headers"]
    )


# Create


def test_create_starts_new_and_pending_for_scoring(client, hr, migrated_engine):
    candidate_id, position_id = _candidate(migrated_engine), _position(client, hr)

    app = _created(client, hr, candidate_id, position_id)

    assert app["stage"] == "new"
    assert app["scoring_status"] == "pending"
    assert app["candidate_id"] == candidate_id
    assert app["position_id"] == position_id


def test_create_writes_a_creation_event_by_the_current_user(
    client, hr, migrated_engine
):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))

    assert _events(migrated_engine, app["id"]) == [(None, "new", hr["id"], None)]


def test_duplicate_candidate_and_position_returns_409(client, hr, migrated_engine):
    candidate_id, position_id = _candidate(migrated_engine), _position(client, hr)
    app = _created(client, hr, candidate_id, position_id)

    r = _apply(client, hr, candidate_id, position_id)

    assert r.status_code == 409
    assert len(_events(migrated_engine, app["id"])) == 1


def test_unknown_candidate_or_position_returns_404(client, hr, migrated_engine):
    candidate_id, position_id = _candidate(migrated_engine), _position(client, hr)
    assert _apply(client, hr, candidate_id, position_id).status_code == 201

    assert _apply(client, hr, 10**9, position_id).status_code == 404
    assert _apply(client, hr, candidate_id, 10**9).status_code == 404


def test_closed_position_rejects_applications(client, hr, migrated_engine):
    candidate_id, position_id = _candidate(migrated_engine), _position(client, hr)
    assert _apply(client, hr, candidate_id, position_id).status_code == 201
    other_candidate = _candidate(migrated_engine)
    closed = client.post(f"/api/positions/{position_id}/close", headers=hr["headers"])
    assert closed.status_code == 200, closed.text

    r = _apply(client, hr, other_candidate, position_id)

    assert r.status_code == 422
    listed = client.get(
        f"/api/applications?position_id={position_id}", headers=hr["headers"]
    ).json()
    assert [a["candidate_id"] for a in listed] == [candidate_id]


def test_referral_requires_a_referrer(client, hr, migrated_engine):
    candidate_id, position_id = _candidate(migrated_engine), _position(client, hr)
    assert _apply(client, hr, candidate_id, position_id).status_code == 201

    assert (
        _apply(client, hr, candidate_id, position_id, source="referral").status_code
        == 422
    )
    blank = _apply(
        client, hr, candidate_id, position_id, source="referral", referrer="   "
    )
    assert blank.status_code == 422

    ok = _created(
        client,
        hr,
        _candidate(migrated_engine),
        position_id,
        source="referral",
        referrer="Grace",
    )
    assert ok["referrer"] == "Grace"


def test_referrer_is_rejected_unless_source_is_referral(client, hr, migrated_engine):
    candidate_id, position_id = _candidate(migrated_engine), _position(client, hr)
    assert _apply(client, hr, candidate_id, position_id).status_code == 201

    r = _apply(
        client,
        hr,
        _candidate(migrated_engine),
        position_id,
        source="linkedin",
        referrer="Grace",
    )

    assert r.status_code == 422


def test_protected_routes_require_a_token(client, hr, migrated_engine):
    _created(client, hr, _candidate(migrated_engine), _position(client, hr))

    assert client.get("/api/applications").status_code == 401
    assert client.get("/api/applications", headers=hr["headers"]).status_code == 200


# List and get


def test_list_filters_by_position_and_stage(client, hr, migrated_engine):
    position_a, position_b = _position(client, hr), _position(client, hr)
    in_a = _created(client, hr, _candidate(migrated_engine), position_a)
    _created(client, hr, _candidate(migrated_engine), position_b)
    rejected = _created(client, hr, _candidate(migrated_engine), position_a)
    assert _move(client, hr, rejected["id"], "rejected").status_code == 200

    by_position = client.get(
        f"/api/applications?position_id={position_a}", headers=hr["headers"]
    ).json()
    by_stage = client.get(
        f"/api/applications?position_id={position_a}&stage=new", headers=hr["headers"]
    ).json()

    assert sorted(a["id"] for a in by_position) == sorted([in_a["id"], rejected["id"]])
    assert [a["id"] for a in by_stage] == [in_a["id"]]


def test_get_by_id_returns_the_application_or_404(client, hr, migrated_engine):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))

    found = client.get(f"/api/applications/{app['id']}", headers=hr["headers"])

    assert found.status_code == 200
    assert found.json()["id"] == app["id"]
    assert (
        client.get("/api/applications/999999999", headers=hr["headers"]).status_code
        == 404
    )


def test_unknown_stage_filter_returns_422(client, hr):
    assert (
        client.get(
            "/api/applications?stage=hired-ish", headers=hr["headers"]
        ).status_code
        == 422
    )


# Stage transitions


@pytest.mark.parametrize(
    "to_stage",
    ["scored", "below_threshold", "shortlisted", "interview", "offer", "hired"],
)
def test_new_only_moves_to_rejected(client, hr, migrated_engine, to_stage):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))

    assert _move(client, hr, app["id"], to_stage).status_code == 422
    assert _move(client, hr, app["id"], "rejected").status_code == 200


@pytest.mark.parametrize("from_stage", PIPELINE_STAGES)
def test_any_pipeline_stage_moves_to_rejected(client, hr, migrated_engine, from_stage):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_stage(migrated_engine, app["id"], from_stage)

    r = _move(client, hr, app["id"], "rejected")

    assert r.status_code == 200
    assert r.json()["stage"] == "rejected"


def test_forward_chain_moves_one_step_at_a_time(client, hr, migrated_engine):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_stage(migrated_engine, app["id"], "scored")

    stages = []
    for to_stage in ["shortlisted", "interview", "offer", "hired"]:
        r = _move(client, hr, app["id"], to_stage)
        assert r.status_code == 200, r.text
        stages.append(r.json()["stage"])

    assert stages == ["shortlisted", "interview", "offer", "hired"]


@pytest.mark.parametrize(
    "from_stage, to_stage",
    [
        ("scored", "interview"),
        ("scored", "scored"),
        ("shortlisted", "scored"),
        ("hired", "offer"),
        ("scored", "below_threshold"),
    ],
)
def test_skipping_repeating_or_going_back_is_rejected(
    client, hr, migrated_engine, from_stage, to_stage
):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_stage(migrated_engine, app["id"], from_stage)

    r = _move(client, hr, app["id"], to_stage, reason="HR override")

    assert r.status_code == 422
    assert (
        client.get(f"/api/applications/{app['id']}", headers=hr["headers"]).json()[
            "stage"
        ]
        == from_stage
    )


def test_rejected_is_terminal(client, hr, migrated_engine):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    assert _move(client, hr, app["id"], "rejected").status_code == 200

    for to_stage in ["new", "shortlisted", "rejected"]:
        assert _move(client, hr, app["id"], to_stage, reason="again").status_code == 422


def test_below_threshold_to_shortlisted_requires_a_reason(client, hr, migrated_engine):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_stage(migrated_engine, app["id"], "below_threshold")

    assert _move(client, hr, app["id"], "shortlisted").status_code == 422
    assert _move(client, hr, app["id"], "shortlisted", reason="   ").status_code == 422

    r = _move(client, hr, app["id"], "shortlisted", reason="strong referral")

    assert r.status_code == 200
    assert r.json()["stage"] == "shortlisted"


def test_below_threshold_only_overrides_to_shortlisted(client, hr, migrated_engine):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_stage(migrated_engine, app["id"], "below_threshold")

    assert (
        _move(client, hr, app["id"], "interview", reason="override").status_code == 422
    )


def test_successful_move_writes_one_event_with_from_to_user_and_reason(
    client, hr, migrated_engine
):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_stage(migrated_engine, app["id"], "below_threshold")

    assert (
        _move(
            client, hr, app["id"], "shortlisted", reason="strong referral"
        ).status_code
        == 200
    )

    assert _events(migrated_engine, app["id"]) == [
        (None, "new", hr["id"], None),
        ("below_threshold", "shortlisted", hr["id"], "strong referral"),
    ]


def test_failed_transition_writes_no_event_and_keeps_the_stage(
    client, hr, migrated_engine
):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))

    assert _move(client, hr, app["id"], "shortlisted").status_code == 422

    assert _events(migrated_engine, app["id"]) == [(None, "new", hr["id"], None)]
    assert (
        client.get(f"/api/applications/{app['id']}", headers=hr["headers"]).json()[
            "stage"
        ]
        == "new"
    )


def test_move_on_unknown_application_returns_404(client, hr, migrated_engine):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    assert _move(client, hr, app["id"], "rejected").status_code == 200

    assert _move(client, hr, 999999999, "rejected").status_code == 404


# Append-only stage_event


def test_applications_and_events_cannot_be_updated_or_deleted(
    client, hr, migrated_engine
):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    path = f"/api/applications/{app['id']}"
    assert client.get(path, headers=hr["headers"]).status_code == 200

    # DELETE is now a real operation (remove-readd ticket, step 1); only PUT and PATCH stay 405.
    for method in ["put", "patch"]:
        assert getattr(client, method)(path, headers=hr["headers"]).status_code == 405
    assert client.delete(f"{path}/stage", headers=hr["headers"]).status_code == 405
    assert (
        client.put(
            f"{path}/stage", json={"to_stage": "rejected"}, headers=hr["headers"]
        ).status_code
        == 405
    )


# Rescore


def _set_scoring(engine, application_id, scoring_status, error=None):
    with Session(engine) as session:
        application = session.get(Application, application_id)
        application.scoring_status = scoring_status
        application.scoring_error = error
        session.commit()


def _rescore(client, application_id, headers):
    return client.post(f"/api/applications/{application_id}/rescore", headers=headers)


def test_rescore_requires_a_token(client, hr, migrated_engine):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_scoring(migrated_engine, app["id"], "failed", "boom")

    assert _rescore(client, app["id"], headers={}).status_code == 401
    assert _get_scoring(migrated_engine, app["id"]) == ("failed", "boom")


def test_rescore_failed_application_is_requeued_with_its_error_cleared(
    client, hr, migrated_engine
):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_scoring(migrated_engine, app["id"], "failed", "no text in CV")

    r = _rescore(client, app["id"], hr["headers"])

    assert r.status_code == 200, r.text
    assert r.json()["scoring_status"] == "pending"
    assert _get_scoring(migrated_engine, app["id"]) == ("pending", None)


def test_rescore_done_application_is_requeued(client, hr, migrated_engine):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_scoring(migrated_engine, app["id"], "done")

    assert _rescore(client, app["id"], hr["headers"]).status_code == 200
    assert _get_scoring(migrated_engine, app["id"]) == ("pending", None)


def test_rescore_is_refused_once_the_application_has_moved_past_new(
    client, hr, migrated_engine
):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_scoring(migrated_engine, app["id"], "done")
    _set_stage(migrated_engine, app["id"], "scored")

    assert _rescore(client, app["id"], hr["headers"]).status_code == 409
    assert _get_scoring(migrated_engine, app["id"]) == ("done", None)


@pytest.mark.parametrize("scoring_status", ["pending", "running"])
def test_rescore_is_refused_while_pending_or_running(
    client, hr, migrated_engine, scoring_status
):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_scoring(migrated_engine, app["id"], scoring_status)

    assert _rescore(client, app["id"], hr["headers"]).status_code == 409
    assert _get_scoring(migrated_engine, app["id"]) == (scoring_status, None)


def _get_scoring(engine, application_id):
    with Session(engine) as session:
        application = session.get(Application, application_id)
        return application.scoring_status, application.scoring_error


def _set_scores(engine, application_id, **fields):
    """Stand-in for the scoring worker: sets score/highlights fields directly on the row."""
    with Session(engine) as session:
        application = session.get(Application, application_id)
        for k, v in fields.items():
            setattr(application, k, v)
        session.commit()


def test_stage_move_blocked_behind_a_row_lock_rechecks_the_committed_stage(
    client, hr, migrated_engine
):
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_stage(migrated_engine, app["id"], "scored")
    response = {}

    def post_move():
        response["r"] = _move(client, hr, app["id"], "shortlisted")

    with Session(migrated_engine) as holder:
        holder.execute(
            select(Application).where(Application.id == app["id"]).with_for_update()
        ).one()
        thread = threading.Thread(target=post_move)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            # AUTOCOMMIT: inside one transaction pg_stat_activity is a cached snapshot
            with migrated_engine.connect().execution_options(
                isolation_level="AUTOCOMMIT"
            ) as probe:
                while not probe.execute(
                    text(
                        "SELECT 1 FROM pg_stat_activity "
                        "WHERE wait_event_type = 'Lock' "
                        "AND datname = current_database()"
                    )
                ).first():
                    assert time.monotonic() < deadline, "move never blocked on the row"
                    if not thread.is_alive():
                        break  # no lock wait: the unlocked read already finished
                    time.sleep(0.02)
        finally:
            holder.get(Application, app["id"]).stage = "rejected"
            holder.commit()
            thread.join(timeout=15)

    assert response["r"].status_code == 422
    with Session(migrated_engine) as session:
        assert session.get(Application, app["id"]).stage == "rejected"


# ---------------------------------------------------------------------------
# Score-on-apply helpers (Steps 3–5)
# ---------------------------------------------------------------------------


def _seed_candidate_with_cv(engine):
    """Create a Candidate whose CV bytes are in FakeStorage; return (candidate_id, storage)."""
    digest = uuid.uuid4().hex + uuid.uuid4().hex
    blob_key = f"cv/{digest}.pdf"
    storage = FakeStorage({blob_key: (FIXTURES / "cv_sample.pdf").read_bytes()})
    with Session(engine) as session:
        candidate = Candidate(
            full_name="Ada Lovelace",
            email=f"ada-{uuid.uuid4().hex[:10]}@example.com",
            phone="",
            linkedin_url=None,
            cv_blob_key=blob_key,
            cv_sha256=digest,
            cv_kind="raw",
            cv_uploaded_at=datetime.now(UTC),
        )
        session.add(candidate)
        session.commit()
        return candidate.id, storage


def _position_db(engine, scoring_config=None) -> int:
    """Create an open Position directly in the database; return its id."""
    with Session(engine) as session:
        position = Position(
            title="Backend engineer",
            jd_text="Build reliable Python services with PostgreSQL.",
            values_profile="Takes ownership of incidents.",
            status="open",
            scoring_config=scoring_config or {},
        )
        session.add(position)
        session.commit()
        return position.id


def _scoring_tc(engine, fake_client, fake_storage):
    """Return a TestClient whose scoring job is bound to fake_client / fake_storage."""

    def _get_db():
        with Session(engine) as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db] = _get_db

    sf = sessionmaker(engine)

    def _job():
        return lambda: _drain(sf, client=fake_client, storage=fake_storage)

    app.dependency_overrides[_SCORING_JOB_DEP] = _job

    return TestClient(app)


# ---------------------------------------------------------------------------
# Step 3: happy path – scoring runs after create
# ---------------------------------------------------------------------------


def test_scoring_runs_after_create_happy_path(migrated_engine, hr):
    """POST returns 201 (stage new, scoring_status pending); GET after shows scored."""
    candidate_id, storage = _seed_candidate_with_cv(migrated_engine)
    position_id = _position_db(migrated_engine)
    # TRIAGE_PASS prepended: after implementation calls = [triage, scoring, highlights].
    fake_client = FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    tc = _scoring_tc(migrated_engine, fake_client, storage)

    r = tc.post(
        "/api/applications",
        json={
            "candidate_id": candidate_id,
            "position_id": position_id,
            "source": "manual",
        },
        headers=hr["headers"],
    )

    assert r.status_code == 201, r.text
    body = r.json()
    # Response body is generated before background tasks run.
    assert body["stage"] == "new"
    assert body["scoring_status"] == "pending"

    # TestClient runs background tasks before post() returns; GET reflects final state.
    app_id = body["id"]
    got = tc.get(f"/api/applications/{app_id}", headers=hr["headers"])
    assert got.status_code == 200
    assert got.json()["scoring_status"] == "done"
    assert got.json()["stage"] == "scored"

    # score_hard and highlights are not in the HTTP response; verify via DB row.
    row = _reload_app(migrated_engine, app_id)
    assert row.score_hard == 72
    assert row.highlights is not None
    assert row.triage is not None  # RED: AttributeError – triage not wired in
    assert len(fake_client.calls) == 3  # triage + scoring + highlights


# ---------------------------------------------------------------------------
# Step 4: below-threshold path
# ---------------------------------------------------------------------------


def test_scoring_below_threshold_after_create(migrated_engine, hr):
    """With threshold=100, POST triggers scoring that marks the application below_threshold."""
    candidate_id, storage = _seed_candidate_with_cv(migrated_engine)
    # threshold=100 → score 72 is below → no highlights call (2 LLM calls: triage + scoring)
    position_id = _position_db(migrated_engine, scoring_config={"threshold": 100})
    # TRIAGE_PASS prepended: after implementation calls = [triage, scoring].
    fake_client = FakeClient(TRIAGE_PASS, GOOD_SCORES)
    tc = _scoring_tc(migrated_engine, fake_client, storage)

    r = tc.post(
        "/api/applications",
        json={
            "candidate_id": candidate_id,
            "position_id": position_id,
            "source": "manual",
        },
        headers=hr["headers"],
    )

    assert r.status_code == 201, r.text
    app_id = r.json()["id"]
    got = tc.get(f"/api/applications/{app_id}", headers=hr["headers"])
    assert got.json()["scoring_status"] == "done"
    assert got.json()["stage"] == "below_threshold"
    row = _reload_app(migrated_engine, app_id)
    assert row.triage is not None  # RED: AttributeError
    assert len(fake_client.calls) == 2  # triage + scoring (no highlights for failing)


# ---------------------------------------------------------------------------
# Step 5a: LLM error – POST still 201; GET shows failed
# ---------------------------------------------------------------------------


def test_scoring_llm_error_still_returns_201_and_marks_failed(migrated_engine, hr):
    """LLM failure must not block the 201; GET should show scoring_status failed."""
    candidate_id, storage = _seed_candidate_with_cv(migrated_engine)
    position_id = _position_db(migrated_engine)
    # No tool call in either attempt → score_application raises LLMError
    fake_client = FakeClient()
    fake_client.responses = [text_only(), text_only()]
    tc = _scoring_tc(migrated_engine, fake_client, storage)

    r = tc.post(
        "/api/applications",
        json={
            "candidate_id": candidate_id,
            "position_id": position_id,
            "source": "manual",
        },
        headers=hr["headers"],
    )

    assert r.status_code == 201, r.text
    assert r.json()["scoring_status"] == "pending"

    app_id = r.json()["id"]
    got = tc.get(f"/api/applications/{app_id}", headers=hr["headers"])
    assert got.json()["scoring_status"] == "failed"
    assert got.json()["stage"] == "new"
    row = _reload_app(migrated_engine, app_id)
    assert row.scoring_error  # non-empty error persisted


# ---------------------------------------------------------------------------
# Step 5b: failed POST must not schedule any scoring job
# ---------------------------------------------------------------------------


def test_scoring_job_not_scheduled_on_failed_post(migrated_engine, hr):
    """404 and 409 from POST must not trigger any LLM calls."""
    candidate_id, storage = _seed_candidate_with_cv(migrated_engine)
    position_id = _position_db(migrated_engine)

    # 404: unknown candidate
    missing_client = FakeClient()
    tc = _scoring_tc(migrated_engine, missing_client, storage)
    r = tc.post(
        "/api/applications",
        json={"candidate_id": 10**9, "position_id": position_id, "source": "manual"},
        headers=hr["headers"],
    )
    assert r.status_code == 404
    assert missing_client.calls == []

    # First create succeeds; use it to verify that a successful POST DOES trigger
    # scoring (the contrast that makes the 409 assertion meaningful in GREEN).
    # Triage runs first, so the client needs TRIAGE_PASS prepended.
    first_client = FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    tc1 = _scoring_tc(migrated_engine, first_client, storage)
    r201 = tc1.post(
        "/api/applications",
        json={
            "candidate_id": candidate_id,
            "position_id": position_id,
            "source": "manual",
        },
        headers=hr["headers"],
    )
    assert r201.status_code == 201
    app_id = r201.json()["id"]
    # Verify scoring ran on the happy-path POST (this assertion is the RED failure here).
    assert (
        tc1.get(f"/api/applications/{app_id}", headers=hr["headers"]).json()[
            "scoring_status"
        ]
        == "done"
    )

    # 409: duplicate must not trigger scoring
    dup_client = FakeClient()
    tc2 = _scoring_tc(migrated_engine, dup_client, storage)
    r409 = tc2.post(
        "/api/applications",
        json={
            "candidate_id": candidate_id,
            "position_id": position_id,
            "source": "manual",
        },
        headers=hr["headers"],
    )
    assert r409.status_code == 409
    assert dup_client.calls == []


def test_closed_position_schedules_no_scoring_job(migrated_engine, hr):
    """422 from a closed-position POST must not trigger any LLM calls."""
    candidate_id, storage = _seed_candidate_with_cv(migrated_engine)
    position_id = _position_db(migrated_engine)

    # Close the position directly in the DB.
    with Session(migrated_engine) as session:
        session.get(Position, position_id).status = "closed"
        session.commit()

    closed_client = FakeClient()
    tc = _scoring_tc(migrated_engine, closed_client, storage)
    r = tc.post(
        "/api/applications",
        json={
            "candidate_id": candidate_id,
            "position_id": position_id,
            "source": "manual",
        },
        headers=hr["headers"],
    )

    assert r.status_code == 422
    assert closed_client.calls == []


def test_no_text_cv_still_returns_201_and_marks_failed(migrated_engine, hr):
    """A candidate whose CV has no extractable text: POST 201; GET shows failed."""
    # cv_scanned.pdf is a valid PDF but contains only a scanned image (no text layer).
    digest = uuid.uuid4().hex + uuid.uuid4().hex
    blob_key = f"cv/{digest}.pdf"
    storage = FakeStorage({blob_key: (FIXTURES / "cv_scanned.pdf").read_bytes()})
    with Session(migrated_engine) as session:
        candidate = Candidate(
            full_name="Ada Lovelace",
            email=f"ada-{uuid.uuid4().hex[:10]}@example.com",
            phone="",
            linkedin_url=None,
            cv_blob_key=blob_key,
            cv_sha256=digest,
            cv_kind="raw",
            cv_uploaded_at=datetime.now(UTC),
        )
        session.add(candidate)
        session.commit()
        candidate_id = candidate.id

    position_id = _position_db(migrated_engine)
    fake_client = FakeClient()  # no scripted responses needed: LLM is never called
    tc = _scoring_tc(migrated_engine, fake_client, storage)

    r = tc.post(
        "/api/applications",
        json={
            "candidate_id": candidate_id,
            "position_id": position_id,
            "source": "manual",
        },
        headers=hr["headers"],
    )

    assert r.status_code == 201, r.text
    assert r.json()["scoring_status"] == "pending"

    app_id = r.json()["id"]
    got = tc.get(f"/api/applications/{app_id}", headers=hr["headers"])
    assert got.status_code == 200
    assert got.json()["scoring_status"] == "failed"
    assert got.json()["stage"] == "new"
    row = _reload_app(migrated_engine, app_id)
    assert row.scoring_error  # non-empty; LLM was never called
    assert fake_client.calls == []  # NoTextError is raised before any LLM call


# Detail endpoint – score fields (steps 1-3)


def test_detail_returns_score_fields_when_scored(client, hr, migrated_engine):
    """Step 1: GET /api/applications/{id} returns all scoring fields with their values."""
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    rationale = {
        "hard": {"score": 80, "evidence": ["Five years of Python"], "gaps": []},
        "soft": {"score": 70, "evidence": ["Led a team"], "gaps": ["Little mentoring"]},
        "cultural": {"score": None, "evidence": [], "gaps": [], "note": "no profile"},
    }
    hi = {
        "strengths": ["Ships Python"],
        "weaknesses": ["No Kafka"],
        "summary": "Strong candidate.",
        "questions": ["Walk me through your last migration."],
    }
    _set_scores(
        migrated_engine,
        app["id"],
        scoring_status="done",
        score_hard=80,
        score_soft=70,
        score_cultural=None,
        score_rationale=rationale,
        weighted_score=78.4,
        passed=True,
        highlights=hi,
    )

    detail = client.get(f"/api/applications/{app['id']}", headers=hr["headers"]).json()

    assert detail["score_hard"] == 80
    assert detail["score_soft"] == 70
    assert detail["score_cultural"] is None
    assert detail["score_rationale"] == rationale
    assert pytest.approx(detail["weighted_score"]) == 78.4
    assert detail["passed"] is True
    assert detail["highlights"] == hi
    # scoring_error key must be present and null (not missing)
    assert "scoring_error" in detail
    assert detail["scoring_error"] is None


def test_detail_includes_all_score_keys_with_null_when_pending(
    client, hr, migrated_engine
):
    """Step 2a: a freshly created (pending) application has all score keys present and null."""
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))

    detail = client.get(f"/api/applications/{app['id']}", headers=hr["headers"]).json()

    for key in (
        "scoring_error",
        "score_hard",
        "score_soft",
        "score_cultural",
        "score_rationale",
        "weighted_score",
        "passed",
        "highlights",
    ):
        assert key in detail, f"key {key!r} missing from detail response"
        assert detail[key] is None, f"expected {key!r} to be null, got {detail[key]!r}"


def test_detail_includes_scoring_error_and_null_scores_when_failed(
    client, hr, migrated_engine
):
    """Step 2b: a failed application carries scoring_error and all score fields null."""
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_scoring(migrated_engine, app["id"], "failed", "CV has no extractable text")

    detail = client.get(f"/api/applications/{app['id']}", headers=hr["headers"]).json()

    assert detail["scoring_error"] == "CV has no extractable text"
    for key in (
        "score_hard",
        "score_soft",
        "score_cultural",
        "score_rationale",
        "weighted_score",
        "passed",
        "highlights",
    ):
        assert key in detail, f"key {key!r} missing from detail response"
        assert detail[key] is None, f"expected {key!r} to be null, got {detail[key]!r}"


def test_detail_returns_stage_events_oldest_first(client, hr, migrated_engine):
    """Step 3: stage_events has creation event, system event, and HR move in insertion order."""
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    # Insert a system StageEvent (by_user_id=None) standing in for the scoring worker
    with Session(migrated_engine) as session:
        session.add(
            StageEvent(
                application_id=app["id"],
                from_stage="new",
                to_stage="scored",
                by_user_id=None,
            )
        )
        session.commit()
    _set_stage(migrated_engine, app["id"], "scored")
    r = _move(client, hr, app["id"], "shortlisted", reason="not a fit")
    assert r.status_code == 200

    detail = client.get(f"/api/applications/{app['id']}", headers=hr["headers"]).json()

    assert "stage_events" in detail
    events = detail["stage_events"]
    assert len(events) == 3

    # Event 0: creation – from_stage null, by_user = hr email
    assert events[0]["from_stage"] is None
    assert events[0]["to_stage"] == "new"
    assert events[0]["by_user"] == hr["email"]
    assert events[0]["reason"] is None

    # Event 1: system (scoring worker) – by_user null
    assert events[1]["from_stage"] == "new"
    assert events[1]["to_stage"] == "scored"
    assert events[1]["by_user"] is None

    # Event 2: HR move with reason
    assert events[2]["from_stage"] == "scored"
    assert events[2]["to_stage"] == "shortlisted"
    assert events[2]["by_user"] == hr["email"]
    assert events[2]["reason"] == "not a fit"

    # IDs are ascending (oldest first)
    assert events[0]["id"] < events[1]["id"] < events[2]["id"]

    # Each event has a parseable ISO-8601 timestamp
    for ev in events:
        assert isinstance(ev["id"], int)
        datetime.fromisoformat(ev["at"])  # must not raise


def test_detail_stage_events_exclude_other_applications(client, hr, migrated_engine):
    """Step 3: events from other applications must not bleed into the response."""
    pos = _position(client, hr)
    app_a = _created(client, hr, _candidate(migrated_engine), pos)
    app_b = _created(client, hr, _candidate(migrated_engine), pos)
    # Move app_b so it has an extra event
    assert _move(client, hr, app_b["id"], "rejected").status_code == 200

    detail = client.get(
        f"/api/applications/{app_a['id']}", headers=hr["headers"]
    ).json()

    assert len(detail["stage_events"]) == 1
    event_ids_in_detail = {ev["id"] for ev in detail["stage_events"]}
    with Session(migrated_engine) as session:
        for ev_id in event_ids_in_detail:
            ev = session.get(StageEvent, ev_id)
            assert ev.application_id == app_a["id"], (
                f"event {ev_id} belongs to application {ev.application_id}, not {app_a['id']}"
            )


# Regression guard – list / create / rescore / stage-move keep the original 7 keys (step 4)

_VIEW_KEYS = frozenset(
    {
        "id",
        "candidate_id",
        "position_id",
        "source",
        "referrer",
        "stage",
        "scoring_status",
    }
)


def test_list_response_has_only_view_keys(client, hr, migrated_engine):
    """Step 4: GET /api/applications returns objects with exactly the 7 original keys."""
    _created(client, hr, _candidate(migrated_engine), _position(client, hr))

    items = client.get("/api/applications", headers=hr["headers"]).json()

    assert len(items) >= 1
    for item in items:
        extra = set(item.keys()) - _VIEW_KEYS
        assert not extra, f"unexpected keys in list response: {extra}"
        missing = _VIEW_KEYS - set(item.keys())
        assert not missing, f"missing keys in list response: {missing}"


def test_create_response_has_only_view_keys(client, hr, migrated_engine):
    """Step 4: POST /api/applications returns exactly the 7 original keys."""
    r = _apply(client, hr, _candidate(migrated_engine), _position(client, hr))
    assert r.status_code == 201

    extra = set(r.json().keys()) - _VIEW_KEYS
    assert not extra, f"unexpected keys in create response: {extra}"
    missing = _VIEW_KEYS - set(r.json().keys())
    assert not missing, f"missing keys in create response: {missing}"


def test_rescore_response_has_only_view_keys(client, hr, migrated_engine):
    """Step 4: POST /api/applications/{id}/rescore returns exactly the 7 original keys."""
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_scoring(migrated_engine, app["id"], "failed", "err")

    r = _rescore(client, app["id"], hr["headers"])
    assert r.status_code == 200

    extra = set(r.json().keys()) - _VIEW_KEYS
    assert not extra, f"unexpected keys in rescore response: {extra}"
    missing = _VIEW_KEYS - set(r.json().keys())
    assert not missing, f"missing keys in rescore response: {missing}"


def test_stage_move_response_has_only_view_keys(client, hr, migrated_engine):
    """Step 4: POST /api/applications/{id}/stage returns exactly the 7 original keys."""
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))

    r = _move(client, hr, app["id"], "rejected")
    assert r.status_code == 200

    extra = set(r.json().keys()) - _VIEW_KEYS
    assert not extra, f"unexpected keys in stage-move response: {extra}"
    missing = _VIEW_KEYS - set(r.json().keys())
    assert not missing, f"missing keys in stage-move response: {missing}"


# ---------------------------------------------------------------------------
# Step 9: GET /applications/{id} returns `triage`; ?stage=needs_review filters
# ---------------------------------------------------------------------------


def _set_triage(engine, application_id, triage_dict):
    """Set the triage JSONB column directly (fails in RED: column does not exist)."""
    with Session(engine) as session:
        app = session.get(Application, application_id)
        app.triage = triage_dict  # RED: AttributeError – triage column absent
        session.commit()


def test_detail_returns_triage_field_when_set(client, hr, migrated_engine):
    """Step 9: GET /api/applications/{id} must include a 'triage' key.

    RED failure: either AttributeError from _set_triage (triage column absent)
    or 'triage' missing from the response (DETAIL_FIELDS not updated yet).
    """
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    triage_data = {"outcome": "passed", "filters": [], "model_version": "test-model"}
    _set_triage(migrated_engine, app["id"], triage_data)  # RED: AttributeError

    detail = client.get(f"/api/applications/{app['id']}", headers=hr["headers"]).json()

    assert "triage" in detail, (
        f"'triage' key missing from detail response: {list(detail.keys())}"
    )
    assert detail["triage"]["outcome"] == "passed"


def test_detail_returns_null_triage_when_not_set(client, hr, migrated_engine):
    """Step 9: GET returns triage=null when no triage has been run yet.

    RED failure: 'triage' key missing from response (DETAIL_FIELDS not updated).
    """
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))

    detail = client.get(f"/api/applications/{app['id']}", headers=hr["headers"]).json()

    assert "triage" in detail, (
        f"'triage' key missing from detail response: {list(detail.keys())}"
    )
    assert detail["triage"] is None


def test_list_filters_by_needs_review_stage(client, hr, migrated_engine):
    """Step 9: GET /applications?stage=needs_review returns only needs_review applications.

    RED failure: 422 because 'needs_review' is not in STAGES (Literal validation rejects it).
    """
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_stage(
        migrated_engine, app["id"], "needs_review"
    )  # RED: Postgres enum violation

    r = client.get("/api/applications?stage=needs_review", headers=hr["headers"])

    assert r.status_code == 200, r.text  # RED: 422 because needs_review not in STAGES
    ids = [a["id"] for a in r.json()]
    assert app["id"] in ids


# ---------------------------------------------------------------------------
# Step 10: HR resolves needs_review → new (requires reason; re-queues scoring; skips triage)
# ---------------------------------------------------------------------------


def _set_needs_review_with_triage(engine, application_id):
    """Move an application to needs_review and set a triage dict (fails in RED)."""
    with Session(engine) as session:
        app = session.get(Application, application_id)
        app.stage = "needs_review"  # RED: Postgres enum violation (enum value absent)
        app.triage = {  # RED: AttributeError (triage column absent)
            "outcome": "needs_review",
            "filters": [
                {"requirement": "Inglés avanzado", "verdict": "unknown", "evidence": []}
            ],
            "model_version": "test-model",
        }
        session.commit()


def test_needs_review_to_new_requires_reason(client, hr, migrated_engine):
    """Step 10: POST /stage {to_stage:'new'} from needs_review is 422 without reason.

    RED failure: _set_needs_review_with_triage raises (Postgres enum or AttributeError).
    """
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_needs_review_with_triage(migrated_engine, app["id"])  # RED: DB/attribute error

    # Without reason → 422
    r_no_reason = _move(client, hr, app["id"], "new")
    assert r_no_reason.status_code == 422

    # With reason → 200
    r_with_reason = _move(client, hr, app["id"], "new", reason="confirmed in interview")
    assert r_with_reason.status_code == 200
    assert r_with_reason.json()["stage"] == "new"


def test_needs_review_to_new_sets_scoring_pending_and_schedules_job(
    migrated_engine, hr
):
    """Step 10: move needs_review → new sets scoring_status=pending and runs the scoring job.

    After the move and worker drain (with only a scoring reply, no triage reply),
    the stage is scored/below_threshold and the client got no triage call.

    RED failure: _set_needs_review_with_triage raises.
    """
    candidate_id, storage = _seed_candidate_with_cv(migrated_engine)
    position_id = _position_db(migrated_engine)

    # Create app normally.
    plain_client = FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    tc_create = _scoring_tc(migrated_engine, plain_client, storage)
    r201 = tc_create.post(
        "/api/applications",
        json={
            "candidate_id": candidate_id,
            "position_id": position_id,
            "source": "manual",
        },
        headers=hr["headers"],
    )
    assert r201.status_code == 201
    app_id = r201.json()["id"]

    # Force the application into needs_review with triage saved.
    _set_needs_review_with_triage(migrated_engine, app_id)  # RED: raises
    _set_scoring(migrated_engine, app_id, "done")

    # Only 1 scripted reply: scoring (no triage, since triage is already saved).
    rescore_client = FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS)
    tc_move = _scoring_tc(migrated_engine, rescore_client, storage)
    r_move = tc_move.post(
        f"/api/applications/{app_id}/stage",
        json={"to_stage": "new", "reason": "confirmed English in interview"},
        headers=hr["headers"],
    )
    assert r_move.status_code == 200  # RED: 422 (not allowed from needs_review to new)

    row = _reload_app(migrated_engine, app_id)
    assert row.stage in ("scored", "below_threshold")
    assert row.scoring_status == "done"
    # Triage dict unchanged (not re-run).
    assert row.triage is not None
    assert row.triage["outcome"] == "needs_review"
    # Only scoring (+ highlights) calls, no triage call.
    assert len(rescore_client.calls) == 2


def test_needs_review_to_rejected_still_works(client, hr, migrated_engine):
    """Step 10: needs_review → rejected works through the existing 'any stage → rejected' rule.

    RED failure: _set_needs_review_with_triage raises.
    """
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_needs_review_with_triage(migrated_engine, app["id"])  # RED: raises

    r = _move(client, hr, app["id"], "rejected")
    assert r.status_code == 200
    assert r.json()["stage"] == "rejected"


def test_needs_review_to_other_stage_returns_422(client, hr, migrated_engine):
    """Step 10: any move out of needs_review other than 'new' or 'rejected' returns 422.

    RED failure: _set_needs_review_with_triage raises.
    """
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_needs_review_with_triage(migrated_engine, app["id"])  # RED: raises

    for to_stage in ["scored", "shortlisted", "interview", "hired"]:
        r = _move(client, hr, app["id"], to_stage)
        assert r.status_code == 422, f"expected 422 for needs_review → {to_stage}"


# ---------------------------------------------------------------------------
# DELETE application – remove-readd ticket
# ---------------------------------------------------------------------------


def test_delete_removes_application_and_stage_events_returns_view(
    client, hr, migrated_engine
):
    """Step 1: DELETE returns 200 with the 7-key view.
    After the call: GET 404, list no longer includes it, stage_events are gone,
    but the candidate row is intact."""
    candidate_id = _candidate(migrated_engine)
    position_id = _position(client, hr)
    app = _created(client, hr, candidate_id, position_id)
    app_id = app["id"]
    # sanity: row is there before the delete
    assert (
        client.get(f"/api/applications/{app_id}", headers=hr["headers"]).status_code
        == 200
    )

    r = client.delete(f"/api/applications/{app_id}", headers=hr["headers"])

    assert r.status_code == 200
    body = r.json()
    # returns exactly the 7-key view
    assert set(body.keys()) == set(_VIEW_KEYS)
    assert body["id"] == app_id
    assert body["candidate_id"] == candidate_id
    assert body["position_id"] == position_id
    # row is gone
    assert (
        client.get(f"/api/applications/{app_id}", headers=hr["headers"]).status_code
        == 404
    )
    # list no longer includes the removed application
    listed = client.get(
        f"/api/applications?position_id={position_id}", headers=hr["headers"]
    ).json()
    assert app_id not in [a["id"] for a in listed]
    # stage_events for this application are deleted too
    with Session(migrated_engine) as session:
        remaining = session.scalars(
            select(StageEvent).where(StageEvent.application_id == app_id)
        ).all()
        assert list(remaining) == []
    # candidate row survives
    with Session(migrated_engine) as session:
        assert session.get(Candidate, candidate_id) is not None


def test_delete_response_has_only_view_keys(client, hr, migrated_engine):
    """Step 1: DELETE /api/applications/{id} response has exactly the 7 original view keys."""
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))

    r = client.delete(f"/api/applications/{app['id']}", headers=hr["headers"])

    assert r.status_code == 200
    extra = set(r.json().keys()) - _VIEW_KEYS
    assert not extra, f"unexpected keys in delete response: {extra}"
    missing = _VIEW_KEYS - set(r.json().keys())
    assert not missing, f"missing keys in delete response: {missing}"


def test_delete_removes_application_from_any_stage(client, hr, migrated_engine):
    """Step 1: Removal is allowed from any pipeline stage (not just 'new')."""
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_stage(migrated_engine, app["id"], "shortlisted")

    r = client.delete(f"/api/applications/{app['id']}", headers=hr["headers"])

    assert r.status_code == 200
    with Session(migrated_engine) as session:
        assert session.get(Application, app["id"]) is None


def test_delete_unknown_application_returns_404(client, hr, migrated_engine):
    """Step 2: DELETE on an unknown id returns 404 'Application not found'."""
    r = client.delete("/api/applications/999999999", headers=hr["headers"])

    assert r.status_code == 404
    assert r.json()["detail"] == "Application not found"


def test_delete_without_token_returns_401(client, hr, migrated_engine):
    """Step 2: DELETE without an auth token returns 401."""
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))

    r = client.delete(f"/api/applications/{app['id']}")  # no headers

    assert r.status_code == 401
    # row untouched
    assert (
        client.get(f"/api/applications/{app['id']}", headers=hr["headers"]).status_code
        == 200
    )


def test_delete_refused_while_scoring_running_returns_409(client, hr, migrated_engine):
    """Step 3: DELETE returns 409 when scoring_status is 'running'; row and events remain."""
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    _set_scoring(migrated_engine, app["id"], "running")

    r = client.delete(f"/api/applications/{app['id']}", headers=hr["headers"])

    assert r.status_code == 409
    # row is still there
    assert (
        client.get(f"/api/applications/{app['id']}", headers=hr["headers"]).status_code
        == 200
    )
    # events are still there
    with Session(migrated_engine) as session:
        events = session.scalars(
            select(StageEvent).where(StageEvent.application_id == app["id"])
        ).all()
        assert list(events) != []


def test_delete_allowed_while_scoring_pending(client, hr, migrated_engine):
    """Step 3: A pending row (not yet claimed) may be deleted; it returns 200 and the row is gone."""
    app = _created(client, hr, _candidate(migrated_engine), _position(client, hr))
    # scoring_status is already 'pending' from creation

    r = client.delete(f"/api/applications/{app['id']}", headers=hr["headers"])

    assert r.status_code == 200
    with Session(migrated_engine) as session:
        assert session.get(Application, app["id"]) is None


def test_delete_with_for_update_blocks_until_lock_released(client, hr, migrated_engine):
    """Step 3 (Lessons): DELETE must acquire a FOR UPDATE row lock.
    A competing transaction holds the lock and writes scoring_status=running (uncommitted).
    DELETE must block until the competitor commits; it then reads status=running and returns 409.
    Without with_for_update=True, DELETE reads the stale pending status and returns 200 instead."""
    candidate_id = _candidate(migrated_engine)
    position_id = _position(client, hr)
    app = _created(client, hr, candidate_id, position_id)
    app_id = app["id"]
    response: dict = {}

    def do_delete():
        response["r"] = client.delete(
            f"/api/applications/{app_id}", headers=hr["headers"]
        )

    with Session(migrated_engine) as holder:
        # Hold the row lock and set running (not committed yet)
        app_row = holder.execute(
            select(Application).where(Application.id == app_id).with_for_update()
        ).scalar_one()
        app_row.scoring_status = "running"

        thread = threading.Thread(target=do_delete)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            # Poll from an AUTOCOMMIT connection (a regular transaction sees a snapshot)
            with migrated_engine.connect().execution_options(
                isolation_level="AUTOCOMMIT"
            ) as probe:
                while not probe.execute(
                    text(
                        "SELECT 1 FROM pg_stat_activity "
                        "WHERE wait_event_type = 'Lock' "
                        "AND datname = current_database()"
                    )
                ).first():
                    assert time.monotonic() < deadline, (
                        "DELETE never blocked on the row lock"
                    )
                    if not thread.is_alive():
                        break  # DELETE returned immediately (no lock acquired)
                    time.sleep(0.02)
        finally:
            holder.commit()  # release lock and commit scoring_status=running
            thread.join(timeout=15)

    # DELETE acquired the lock, saw running status, and returned 409
    assert response["r"].status_code == 409
    # Row still present (409 means no deletion occurred)
    with Session(migrated_engine) as session:
        assert session.get(Application, app_id) is not None


def test_pending_app_deleted_before_drain_is_not_claimed(migrated_engine, hr):
    """Step 3: A pending row deleted before drain() is never claimed for scoring."""
    candidate_id, storage = _seed_candidate_with_cv(migrated_engine)
    position_id = _position_db(migrated_engine)

    # Use a noop scoring client so the app stays pending after POST
    def _get_db():
        with Session(migrated_engine) as session:
            yield session

    noop_app = create_app()
    noop_app.dependency_overrides[get_db] = _get_db
    noop_app.dependency_overrides[_SCORING_JOB_DEP] = lambda: lambda: None
    tc = TestClient(noop_app)

    r = tc.post(
        "/api/applications",
        json={
            "candidate_id": candidate_id,
            "position_id": position_id,
            "source": "manual",
        },
        headers=hr["headers"],
    )
    assert r.status_code == 201
    assert r.json()["scoring_status"] == "pending"
    app_id = r.json()["id"]

    # Delete the pending app
    del_r = tc.delete(f"/api/applications/{app_id}", headers=hr["headers"])
    assert del_r.status_code == 200  # FAILS in RED (endpoint not implemented → 405)

    # Drain must find nothing to claim (the pending row was deleted)
    fresh_client = FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS)
    sf = sessionmaker(migrated_engine)
    _drain(sf, client=fresh_client, storage=storage)
    assert fresh_client.calls == [], "drain claimed a deleted pending application"


def test_delete_then_readd_creates_fresh_application_with_full_scoring(
    migrated_engine, hr
):
    """Step 4: Create, score, DELETE, then re-POST the same candidate+position.
    Returns 201 with a NEW id, stage=new, scoring_status=pending, one new creation
    stage_event.  After the scoring job runs the new row is scored from scratch."""
    candidate_id, storage = _seed_candidate_with_cv(migrated_engine)
    position_id = _position_db(migrated_engine)

    # -- First application: create and score --
    # TRIAGE_PASS prepended: create now calls triage, then scoring, then highlights.
    fake_client_1 = FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    tc1 = _scoring_tc(migrated_engine, fake_client_1, storage)
    r1 = tc1.post(
        "/api/applications",
        json={
            "candidate_id": candidate_id,
            "position_id": position_id,
            "source": "manual",
        },
        headers=hr["headers"],
    )
    assert r1.status_code == 201
    app1_id = r1.json()["id"]
    # Scoring background task ran synchronously; row should be scored
    got1 = tc1.get(f"/api/applications/{app1_id}", headers=hr["headers"])
    assert got1.json()["stage"] == "scored"
    assert got1.json()["scoring_status"] == "done"

    # -- Delete the scored application --
    del_r = tc1.delete(f"/api/applications/{app1_id}", headers=hr["headers"])
    assert del_r.status_code == 200  # FAILS in RED (endpoint not implemented → 405)
    assert del_r.json()["id"] == app1_id
    assert (
        tc1.get(f"/api/applications/{app1_id}", headers=hr["headers"]).status_code
        == 404
    )

    # -- Re-add: same candidate, same position --
    fake_client_2 = FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)
    tc2 = _scoring_tc(migrated_engine, fake_client_2, storage)
    r2 = tc2.post(
        "/api/applications",
        json={
            "candidate_id": candidate_id,
            "position_id": position_id,
            "source": "manual",
        },
        headers=hr["headers"],
    )
    assert r2.status_code == 201, r2.text
    app2 = r2.json()

    # New id, fresh creation state
    assert app2["id"] != app1_id
    assert app2["stage"] == "new"
    assert app2["scoring_status"] == "pending"

    # Two stage_events: creation then scored (scoring background task ran during POST)
    events = _events(migrated_engine, app2["id"])
    assert len(events) == 2
    assert events[0] == (None, "new", hr["id"], None)
    assert events[1] == ("new", "scored", None, None)

    # Scoring ran again (background task already fired during POST)
    got2 = tc2.get(f"/api/applications/{app2['id']}", headers=hr["headers"])
    assert got2.json()["scoring_status"] == "done"
    assert got2.json()["stage"] == "scored"
    # Fresh scores – nothing carried over from the first application
    row2 = _reload_app(migrated_engine, app2["id"])
    assert row2.score_hard == 72
    assert row2.highlights is not None
    assert len(fake_client_2.calls) == 3  # triage + scoring + highlights
