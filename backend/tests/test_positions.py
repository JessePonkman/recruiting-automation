import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import create_access_token
from app.db import get_db
from app.main import create_app
from app.models import User

SECRET = secrets.token_urlsafe(32)
JD = "We need a backend engineer who ships small, tested services."


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)


@pytest.fixture
def client(migrated_engine):
    def _get_db():
        with Session(migrated_engine) as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db] = _get_db
    return TestClient(app)


@pytest.fixture
def auth(migrated_engine):
    with Session(migrated_engine) as session:
        user = User(
            email=f"hr-{uuid.uuid4().hex[:10]}@example.com", password_hash="unused"
        )
        session.add(user)
        session.commit()
        return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def _body(**overrides):
    body = {"title": "Backend engineer", "jd_text": JD}
    body.update(overrides)
    return body


def _config(weights=None, **fields):
    weights = weights if weights is not None else {"hard": 5, "soft": 2, "cultural": 3}
    return {"weights": weights, **fields}


def _create(client, auth, **overrides):
    r = client.post("/api/positions", json=_body(**overrides), headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


def test_omitted_config_gets_defaults_and_weights_sum_to_one(client, auth):
    position = _create(client, auth)

    config = position["scoring_config"]
    assert config["weights"] == pytest.approx(
        {"hard": 0.5, "soft": 0.2, "cultural": 0.3}
    )
    assert sum(config["weights"].values()) == pytest.approx(1.0)
    assert config["hard_floor"] == 50
    assert config["threshold"] == 65


def test_submitted_weights_are_normalized_on_save(client, auth):
    created = _create(client, auth, scoring_config=_config())

    fetched = client.get(f"/api/positions/{created['id']}", headers=auth).json()

    assert fetched["scoring_config"]["weights"] == pytest.approx(
        {"hard": 0.5, "soft": 0.2, "cultural": 0.3}
    )


def test_partial_config_fills_missing_fields_with_defaults(client, auth):
    position = _create(client, auth, scoring_config={"threshold": 80})

    assert position["scoring_config"]["threshold"] == 80
    assert position["scoring_config"]["hard_floor"] == 50
    assert position["scoring_config"]["weights"] == pytest.approx(
        {"hard": 0.5, "soft": 0.2, "cultural": 0.3}
    )


@pytest.mark.parametrize(
    "scoring_config",
    [
        _config({"hard": -1, "soft": 2, "cultural": 3}),
        _config({"hard": 0, "soft": 0, "cultural": 0}),
        _config(threshold=101),
        _config(threshold=-1),
        _config(hard_floor=101),
        _config(hard_floor=-0.5),
        _config({"hard": 1, "soft": 1}),
    ],
    ids=[
        "negative-weight",
        "all-zero-weights",
        "threshold-above-100",
        "threshold-below-0",
        "hard-floor-above-100",
        "hard-floor-below-0",
        "missing-weight",
    ],
)
def test_invalid_scoring_config_is_rejected_on_create(client, auth, scoring_config):
    r = client.post(
        "/api/positions",
        json=_body(scoring_config=scoring_config),
        headers=auth,
    )

    assert r.status_code == 422


@pytest.mark.parametrize("jd_text", ["", "   ", None])
def test_jd_text_must_be_non_empty(client, auth, jd_text):
    body = _body(jd_text=jd_text)

    r = client.post("/api/positions", json=body, headers=auth)

    assert r.status_code == 422


def test_created_position_can_be_fetched_and_listed(client, auth):
    created = _create(client, auth, title="Data analyst")

    fetched = client.get(f"/api/positions/{created['id']}", headers=auth)
    listed = client.get("/api/positions", headers=auth)

    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Data analyst"
    assert fetched.json()["jd_text"] == JD
    assert fetched.json()["status"] == "open"
    assert listed.status_code == 200
    assert created["id"] in [p["id"] for p in listed.json()]


def test_unknown_position_is_404(client, auth):
    r = client.get("/api/positions/2147483647", headers=auth)

    assert r.status_code == 404


def test_put_replaces_the_position_fields(client, auth):
    created = _create(client, auth)
    new_body = _body(
        title="Senior backend engineer",
        jd_text="Owns the hiring pipeline services.",
        values_profile="Ownership",
        scoring_config=_config({"hard": 1, "soft": 1, "cultural": 2}, threshold=70),
    )

    r = client.put(f"/api/positions/{created['id']}", json=new_body, headers=auth)
    fetched = client.get(f"/api/positions/{created['id']}", headers=auth).json()

    assert r.status_code == 200
    assert fetched["title"] == "Senior backend engineer"
    assert fetched["jd_text"] == "Owns the hiring pipeline services."
    assert fetched["values_profile"] == "Ownership"
    assert fetched["scoring_config"]["weights"] == pytest.approx(
        {"hard": 0.25, "soft": 0.25, "cultural": 0.5}
    )
    assert fetched["scoring_config"]["threshold"] == 70


def test_put_validates_scoring_config(client, auth):
    created = _create(client, auth)

    r = client.put(
        f"/api/positions/{created['id']}",
        json=_body(scoring_config=_config(threshold=150)),
        headers=auth,
    )

    assert r.status_code == 422


def test_put_unknown_position_is_404(client, auth):
    r = client.put("/api/positions/2147483647", json=_body(), headers=auth)

    assert r.status_code == 404


def test_close_marks_position_closed_and_is_idempotent(client, auth):
    created = _create(client, auth)
    path = f"/api/positions/{created['id']}"

    first = client.post(f"{path}/close", headers=auth)
    second = client.post(f"{path}/close", headers=auth)
    fetched = client.get(path, headers=auth).json()

    assert first.status_code == 200
    assert second.status_code == 200
    assert fetched["status"] == "closed"


def test_close_unknown_position_is_404(client, auth):
    r = client.post("/api/positions/2147483647/close", headers=auth)

    assert r.status_code == 404


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/positions"),
        ("GET", "/api/positions"),
        ("GET", "/api/positions/1"),
        ("PUT", "/api/positions/1"),
        ("POST", "/api/positions/1/close"),
    ],
)
def test_every_position_route_requires_a_token(client, method, path):
    r = client.request(method, path, json={})

    assert r.status_code == 401


OVERFLOW = {"hard": 1e308, "soft": 1e308, "cultural": 0}


def test_weights_whose_sum_overflows_are_rejected_on_create(client, auth):
    title = f"overflow-{uuid.uuid4().hex[:8]}"

    r = client.post(
        "/api/positions",
        json=_body(title=title, scoring_config=_config(OVERFLOW)),
        headers=auth,
    )

    assert r.status_code == 422
    listed = client.get("/api/positions", headers=auth).json()
    assert title not in [p["title"] for p in listed]


def test_weights_whose_sum_overflows_are_rejected_on_put(client, auth):
    created = _create(client, auth, scoring_config=_config(threshold=70))

    r = client.put(
        f"/api/positions/{created['id']}",
        json=_body(scoring_config=_config(OVERFLOW)),
        headers=auth,
    )

    assert r.status_code == 422
    fetched = client.get(f"/api/positions/{created['id']}", headers=auth).json()
    assert fetched["scoring_config"] == created["scoring_config"]
