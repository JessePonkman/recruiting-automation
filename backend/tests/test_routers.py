import uuid

import pytest
from fastapi.testclient import TestClient

from app import routers
from app.main import create_app


@pytest.fixture
def router_dir(tmp_path, monkeypatch):
    """Point the routers package at an empty temp dir so tests never write into the source tree."""
    monkeypatch.setattr(routers, "__path__", [str(tmp_path)])
    return tmp_path


def _module_name() -> str:
    return f"probe_{uuid.uuid4().hex}"


def test_new_router_module_is_served_without_editing_main(router_dir):
    name = _module_name()
    route = f"/probe-{uuid.uuid4().hex}"
    (router_dir / f"{name}.py").write_text(
        "from fastapi import APIRouter\n"
        "router = APIRouter()\n"
        f"@router.get('{route}')\n"
        "def probe():\n"
        "    return {'probe': 'yes'}\n"
    )

    r = TestClient(create_app()).get(route)

    assert r.status_code == 200
    assert r.json() == {"probe": "yes"}


def test_module_without_router_makes_create_app_raise(router_dir):
    (router_dir / f"{_module_name()}.py").write_text("x = 1\n")

    with pytest.raises((AttributeError, RuntimeError, ImportError)):
        create_app()
