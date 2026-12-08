import secrets
import threading
import time
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker
from test_scoring import FIXTURES, GOOD_HIGHLIGHTS, GOOD_SCORES, FakeClient, FakeStorage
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

    for method in ["put", "patch", "delete"]:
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

# A scripted LLM response with no tool_use block → score_application raises LLMError.
_NO_TOOL_RESPONSE = SimpleNamespace(
    model="claude-test-model",
    content=[SimpleNamespace(type="text", text="I cannot score this.")],
)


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
    fake_client = FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS)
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
    assert len(fake_client.calls) == 2  # one scoring call + one highlights call


# ---------------------------------------------------------------------------
# Step 4: below-threshold path
# ---------------------------------------------------------------------------


def test_scoring_below_threshold_after_create(migrated_engine, hr):
    """With threshold=100, POST triggers scoring that marks the application below_threshold."""
    candidate_id, storage = _seed_candidate_with_cv(migrated_engine)
    # threshold=100 → score 72 is below → no highlights call (1 LLM call total)
    position_id = _position_db(migrated_engine, scoring_config={"threshold": 100})
    fake_client = FakeClient(GOOD_SCORES)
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
    assert (
        len(fake_client.calls) == 1
    )  # highlights are not generated for failing candidates


# ---------------------------------------------------------------------------
# Step 5a: LLM error – POST still 201; GET shows failed
# ---------------------------------------------------------------------------


def test_scoring_llm_error_still_returns_201_and_marks_failed(migrated_engine, hr):
    """LLM failure must not block the 201; GET should show scoring_status failed."""
    candidate_id, storage = _seed_candidate_with_cv(migrated_engine)
    position_id = _position_db(migrated_engine)
    # No tool_use block in response → score_application raises LLMError
    fake_client = FakeClient()
    fake_client.messages.responses = [_NO_TOOL_RESPONSE]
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
    first_client = FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS)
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
