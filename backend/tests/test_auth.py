import secrets
import time
import uuid

import jwt
import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import protected
from app.config import Settings
from app.db import get_db
from app.main import create_app
from app.models import User

SECRET = secrets.token_urlsafe(32)


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    return SECRET


@pytest.fixture
def seed_user(migrated_engine):
    def _seed(password: str) -> str:
        email = f"hr-{uuid.uuid4().hex[:10]}@example.com"
        with Session(migrated_engine) as session:
            session.add(
                User(email=email, password_hash=PasswordHasher().hash(password))
            )
            session.commit()
        return email

    return _seed


def _db_override(migrated_engine):
    def _get_db():
        with Session(migrated_engine) as session:
            yield session

    return _get_db


@pytest.fixture
def client(migrated_engine):
    app = create_app()
    app.dependency_overrides[get_db] = _db_override(migrated_engine)
    return TestClient(app)


def _user_id(engine, email: str) -> int:
    with Session(engine) as session:
        return session.execute(select(User.id).where(User.email == email)).scalar_one()


def _login(client, email, password):
    return client.post("/auth/login", json={"email": email, "password": password})


def test_valid_login_returns_jwt_that_expires(client, seed_user, monkeypatch):
    monkeypatch.setenv("JWT_EXPIRE_MINUTES", "5")
    email = seed_user("right-password")

    before = time.time()
    r = _login(client, email, "right-password")
    after = time.time()

    assert r.status_code == 200
    claims = jwt.decode(r.json()["access_token"], SECRET, algorithms=["HS256"])
    assert before + 5 * 60 - 1 <= claims["exp"] <= after + 5 * 60 + 1


def test_login_email_is_case_insensitive(client, seed_user):
    email = seed_user("some-password")

    r = _login(client, email.upper(), "some-password")

    assert r.status_code == 200


def test_wrong_password_and_unknown_email_return_the_same_401(client, seed_user):
    email = seed_user("right-password")

    wrong_password = _login(client, email, "wrong-password")
    unknown_email = _login(
        client, f"nobody-{uuid.uuid4().hex}@example.com", "right-password"
    )

    assert wrong_password.status_code == 401
    assert unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    assert "right-password" not in wrong_password.text


@pytest.fixture
def protected_client(migrated_engine):
    @protected.get("/probe")
    def probe():
        return {"ok": True}

    app = FastAPI()
    app.include_router(protected)
    app.dependency_overrides[get_db] = _db_override(migrated_engine)
    return TestClient(app)


def _token(claims: dict, secret: str = SECRET) -> str:
    return jwt.encode(claims, secret, algorithm="HS256")


def test_protected_route_rejects_missing_token(protected_client):
    r = protected_client.get("/api/probe")

    assert r.status_code == 401
    assert r.headers.get("www-authenticate", "").lower().startswith("bearer")


def test_protected_route_rejects_malformed_token(protected_client):
    r = protected_client.get(
        "/api/probe", headers={"Authorization": "Bearer not-a-jwt"}
    )

    assert r.status_code == 401


def test_protected_route_rejects_expired_token(
    protected_client, seed_user, migrated_engine
):
    user_id = _user_id(migrated_engine, seed_user("pw"))
    now = int(time.time())
    token = _token({"sub": str(user_id), "iat": now - 120, "exp": now - 60})

    r = protected_client.get("/api/probe", headers={"Authorization": f"Bearer {token}"})

    assert r.status_code == 401


def test_protected_route_rejects_forged_token(protected_client):
    now = int(time.time())
    token = _token(
        {"sub": "1", "iat": now, "exp": now + 600}, secret=secrets.token_urlsafe(32)
    )

    r = protected_client.get("/api/probe", headers={"Authorization": f"Bearer {token}"})

    assert r.status_code == 401


def test_protected_route_rejects_token_for_unknown_user(
    protected_client, migrated_engine
):
    now = int(time.time())
    token = _token({"sub": "2147483647", "iat": now, "exp": now + 600})

    r = protected_client.get("/api/probe", headers={"Authorization": f"Bearer {token}"})

    assert r.status_code == 401


def test_protected_route_accepts_token_from_login(
    client, protected_client, seed_user, migrated_engine
):
    email = seed_user("pw-for-probe")
    token = _login(client, email, "pw-for-probe").json()["access_token"]

    r = protected_client.get("/api/probe", headers={"Authorization": f"Bearer {token}"})

    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_login_fails_closed_without_jwt_secret(migrated_engine, seed_user, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "")
    email = seed_user("pw")
    app = create_app()
    app.dependency_overrides[get_db] = _db_override(migrated_engine)
    client = TestClient(app, raise_server_exceptions=False)

    r = _login(client, email, "pw")

    assert r.status_code >= 500
    assert "access_token" not in r.text


def test_jwt_secret_has_no_usable_default(monkeypatch):
    monkeypatch.delenv("JWT_SECRET", raising=False)

    assert Settings(_env_file=None).JWT_SECRET == ""
