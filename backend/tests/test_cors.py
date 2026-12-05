import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture(autouse=True)
def _no_dotenv(tmp_path, monkeypatch):
    """Settings reads .env from the cwd; run from an empty dir so a developer's .env cannot change results."""
    monkeypatch.chdir(tmp_path)


def _preflight(client, origin):
    return client.options(
        "/health",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
    )


def test_default_origin_allowed_and_unlisted_rejected(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    client = TestClient(create_app())
    ok = _preflight(client, "http://localhost:5173")
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    bad = _preflight(client, "http://evil.test")
    assert "access-control-allow-origin" not in bad.headers


def test_cors_origins_env_overrides_default(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", '["http://example.test"]')
    client = TestClient(create_app())
    ok = _preflight(client, "http://example.test")
    assert ok.headers.get("access-control-allow-origin") == "http://example.test"
    old = _preflight(client, "http://localhost:5173")
    assert "access-control-allow-origin" not in old.headers
