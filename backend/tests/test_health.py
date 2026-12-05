from fastapi.testclient import TestClient

from app.main import create_app


def test_health_returns_ok():
    r = TestClient(create_app()).get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
