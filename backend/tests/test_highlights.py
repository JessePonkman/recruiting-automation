import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session
from test_scoring import (
    FIXTURES,
    GOOD_HIGHLIGHTS,
    GOOD_SCORES,
    TRIAGE_PASS,
    FakeClient,
    reload,
    run,
    seed,
)

from app import llm, storage
from app.auth import create_access_token
from app.db import get_db
from app.highlights import Highlights
from app.main import create_app
from app.models import Application, User

PASSING_CONFIG = {
    "weights": {"hard": 0.5, "soft": 0.2, "cultural": 0.3},
    "hard_floor": 0,
    "threshold": 10,
}
FAILING_CONFIG = {
    "weights": {"hard": 0.5, "soft": 0.2, "cultural": 0.3},
    "hard_floor": 0,
    "threshold": 100,
}


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))


def words(n):
    return " ".join(["word"] * n)


def valid_highlights(**overrides):
    return {**GOOD_HIGHLIGHTS, **overrides}


def reload_stage(engine, application_id, *, passed, stage):
    with Session(engine) as session:
        application = session.get(Application, application_id)
        application.passed = passed
        application.stage = stage
        session.commit()


# Schema


def test_schema_accepts_the_count_boundaries_and_a_120_word_summary():
    smallest = valid_highlights(
        strengths=["a", "b", "c"],
        weaknesses=["a", "b"],
        questions=["q1", "q2", "q3", "q4", "q5"],
        summary=words(120),
    )
    largest = valid_highlights(
        strengths=["a", "b", "c", "d", "e"],
        weaknesses=["a", "b", "c", "d"],
        questions=["q1", "q2", "q3", "q4", "q5", "q6", "q7", "q8"],
    )

    Highlights.model_validate(smallest)
    Highlights.model_validate(largest)


@pytest.mark.parametrize(
    "overrides",
    [
        {"strengths": ["a", "b"]},
        {"strengths": ["a", "b", "c", "d", "e", "f"]},
        {"weaknesses": ["a"]},
        {"weaknesses": ["a", "b", "c", "d", "e"]},
        {"questions": ["q1", "q2", "q3", "q4"]},
        {"questions": [f"q{i}" for i in range(9)]},
        {"summary": words(121)},
    ],
)
def test_schema_rejects_counts_and_word_limit_outside_the_ticket(overrides):
    with pytest.raises(ValidationError):
        Highlights.model_validate(valid_highlights(**overrides))


# Scoring path (passers only)


def test_passing_application_gets_highlights_during_scoring(migrated_engine):
    application_id, storage_ = seed(migrated_engine, scoring_config=PASSING_CONFIG)
    # TRIAGE_PASS prepended: after implementation calls = [triage, scoring, highlights].
    client = FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)

    run(migrated_engine, application_id, storage_, client)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.passed is True
    assert application.stage == "scored"
    assert application.highlights == GOOD_HIGHLIGHTS
    assert len(client.calls) == 3  # triage + scoring + highlights


def test_below_threshold_application_gets_no_highlights_and_no_llm_call(
    migrated_engine,
):
    application_id, storage_ = seed(migrated_engine, scoring_config=FAILING_CONFIG)
    # TRIAGE_PASS prepended: after implementation calls = [triage, scoring] (no highlights).
    client = FakeClient(TRIAGE_PASS, GOOD_SCORES)

    run(migrated_engine, application_id, storage_, client)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.passed is False
    assert application.stage == "below_threshold"
    assert application.highlights is None
    assert len(client.calls) == 2  # triage + scoring (no highlights for failing)


def test_failed_highlight_call_keeps_the_scoring_result(migrated_engine):
    application_id, storage_ = seed(migrated_engine, scoring_config=PASSING_CONFIG)
    # TRIAGE_PASS prepended; then scoring; then 2 bad highlights attempts.
    client = FakeClient(TRIAGE_PASS, GOOD_SCORES, {"strengths": []}, {"strengths": []})

    run(migrated_engine, application_id, storage_, client)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.scoring_status == "done"
    assert application.passed is True
    assert application.stage == "scored"
    assert application.highlights is None


# On-demand endpoint


@pytest.fixture
def client(migrated_engine):
    def _get_db():
        with Session(migrated_engine) as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db] = _get_db
    return TestClient(app)


@pytest.fixture
def hr(migrated_engine):
    with Session(migrated_engine) as session:
        user = User(
            email=f"hr-{uuid.uuid4().hex[:10]}@example.com", password_hash="unused"
        )
        session.add(user)
        session.commit()
        return {"headers": {"Authorization": f"Bearer {create_access_token(user.id)}"}}


@pytest.fixture
def fake_cv(monkeypatch):
    """Serves the CV bytes and the scripted LLM client at the adapter boundaries."""
    state = {"cv": "cv_sample.pdf", "client": None}

    def fake_init(self, settings):
        pass

    def fake_get(self, key):
        return (FIXTURES / state["cv"]).read_bytes()

    monkeypatch.setattr(storage.BlobStorage, "__init__", fake_init)
    monkeypatch.setattr(storage.BlobStorage, "get", fake_get)
    monkeypatch.setitem(
        llm.CHAT_MODELS, "google_genai", (lambda **_: state["client"], "GOOGLE_API_KEY")
    )
    return state


def _below_threshold_application(engine):
    application_id, _ = seed(engine, scoring_config=FAILING_CONFIG)
    reload_stage(engine, application_id, passed=False, stage="below_threshold")
    return application_id


def _post(client, application_id, headers=None):
    return client.post(
        f"/api/applications/{application_id}/highlights", headers=headers or {}
    )


def test_on_demand_generates_and_stores_highlights_for_below_threshold(
    client, hr, fake_cv, migrated_engine
):
    application_id = _below_threshold_application(migrated_engine)
    fake_cv["client"] = FakeClient(GOOD_HIGHLIGHTS)

    r = _post(client, application_id, hr["headers"])

    assert r.status_code == 200, r.text
    assert r.json() == GOOD_HIGHLIGHTS
    assert reload(migrated_engine, application_id).highlights == GOOD_HIGHLIGHTS


def test_on_demand_endpoint_requires_authentication(client, fake_cv, migrated_engine):
    application_id = _below_threshold_application(migrated_engine)
    fake_cv["client"] = FakeClient(GOOD_HIGHLIGHTS)

    r = _post(client, application_id)

    assert r.status_code == 401
    assert reload(migrated_engine, application_id).highlights is None


def test_on_demand_unknown_application_returns_404(client, hr, fake_cv):
    fake_cv["client"] = FakeClient(GOOD_HIGHLIGHTS)

    r = _post(client, 2_000_000_000, hr["headers"])

    assert r.status_code == 404


def test_on_demand_cv_without_text_returns_422(client, hr, fake_cv, migrated_engine):
    application_id = _below_threshold_application(migrated_engine)
    fake_cv["cv"] = "cv_scanned.pdf"
    fake_cv["client"] = FakeClient()

    r = _post(client, application_id, hr["headers"])

    assert r.status_code == 422
    assert reload(migrated_engine, application_id).highlights is None


def test_on_demand_invalid_model_output_returns_502(
    client, hr, fake_cv, migrated_engine
):
    application_id = _below_threshold_application(migrated_engine)
    fake_cv["client"] = FakeClient({"strengths": []}, {"strengths": []})

    r = _post(client, application_id, hr["headers"])

    assert r.status_code == 502
    assert reload(migrated_engine, application_id).highlights is None


def test_on_demand_sdk_rate_limit_returns_502(client, hr, fake_cv, migrated_engine):
    application_id = _below_threshold_application(migrated_engine)

    class RateLimitError(Exception):
        """Stands in for a provider 429 raised after the client's own retries."""

    class RateLimited:
        def bind_tools(self, tools, tool_choice=None):
            return self

        def invoke(self, messages):
            raise RateLimitError("429 rate limited")

    fake_cv["client"] = RateLimited()

    r = _post(client, application_id, hr["headers"])

    assert r.status_code == 502
    assert reload(migrated_engine, application_id).highlights is None
