"""
Step 1 – Backend serves the built SPA when FRONTEND_DIST is set.

Red phase: Settings does not yet have FRONTEND_DIST, and create_app() does not
mount any static files, so every route-miss falls through to FastAPI's JSON 404.
"""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

INDEX_HTML = '<!doctype html><html><body><div id="root"></div></body></html>'


@pytest.fixture(autouse=True)
def _no_dotenv(tmp_path, monkeypatch):
    """Prevent picking up a developer's .env from the cwd."""
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def spa_dir(tmp_path):
    """Minimal frontend/dist: index.html + assets/app.js."""
    (tmp_path / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "app.js").write_text("console.log('app')", encoding="utf-8")
    return tmp_path


@pytest.fixture
def spa_client(spa_dir, monkeypatch):
    """TestClient whose app sees FRONTEND_DIST pointing at a real directory."""
    monkeypatch.setenv("FRONTEND_DIST", str(spa_dir))
    return TestClient(create_app(), raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# Setting itself
# ---------------------------------------------------------------------------


def test_frontend_dist_setting_defaults_to_empty(monkeypatch):
    """Settings must expose FRONTEND_DIST; empty default preserves current behaviour."""
    monkeypatch.delenv("FRONTEND_DIST", raising=False)
    # Will raise AttributeError until the field is added to Settings.
    assert Settings(_env_file=None).FRONTEND_DIST == ""


# ---------------------------------------------------------------------------
# SPA routes (must 200 HTML when FRONTEND_DIST is set)
# ---------------------------------------------------------------------------


def test_root_serves_index_html(spa_client):
    r = spa_client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers.get("content-type", "")
    assert '<div id="root">' in r.text


def test_spa_subpath_serves_index_html(spa_client):
    """Deep SPA routes such as /positions/5/pipeline must fall through to index.html."""
    r = spa_client.get("/positions/5/pipeline")
    assert r.status_code == 200
    assert "text/html" in r.headers.get("content-type", "")
    assert '<div id="root">' in r.text


def test_assets_file_is_served(spa_client):
    r = spa_client.get("/assets/app.js")
    assert r.status_code == 200
    assert "console.log" in r.text


# ---------------------------------------------------------------------------
# Existing routes must be unaffected by FRONTEND_DIST
# ---------------------------------------------------------------------------


def test_health_still_returns_json(spa_client):
    r = spa_client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_unknown_api_path_returns_json_404_not_html(spa_client):
    """The SPA fallback must NOT swallow /api/* routes; FastAPI must handle them."""
    r = spa_client.get("/api/does-not-exist")
    assert r.status_code == 404
    assert r.headers.get("content-type", "").startswith("application/json")
    assert "<html" not in r.text.lower()
