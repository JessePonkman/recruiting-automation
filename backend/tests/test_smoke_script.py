"""
Step 3 – scripts/smoke.sh BASE_URL EMAIL.

Starts a real uvicorn on a free port against the shared migrated database (no
MinIO CV uploads are tested here), creates a user, then exercises three
scenarios:

  1. Correct password  → exit 0.
  2. Wrong password    → exit non-zero; output names "login"; password never echoed.
  3. Unreachable URL   → exit non-zero; output names "health".
"""

import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from sqlalchemy.orm import Session

from app.models import User

WKDIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]
SMOKE_SCRIPT = WKDIR / "scripts" / "smoke.sh"

_SMOKE_JWT = secrets.token_urlsafe(32)


# ---------------------------------------------------------------------------
# Session-scoped fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def smoke_creds(migrated_engine):
    """Insert a persistent test user into the shared migrated DB."""
    email = f"smoke-{uuid.uuid4().hex[:8]}@example.test"
    password = secrets.token_urlsafe(16)
    with Session(migrated_engine) as s:
        s.add(User(email=email, password_hash=PasswordHasher().hash(password)))
        s.commit()
    return {"email": email, "password": password}


@pytest.fixture(scope="session")
def smoke_base_url(migrated_engine):
    """Start uvicorn on a free port using the session's migrated database."""
    db_url = migrated_engine.url.render_as_string(hide_password=False)
    with socket.socket() as sock:
        sock.bind(("", 0))
        port = sock.getsockname()[1]

    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "PYTHONPATH": str(BACKEND_DIR),
        "DATABASE_URL": db_url,
        "JWT_SECRET": _SMOKE_JWT,
        "S3_ENDPOINT_URL": "http://localhost:9000",
        "S3_ACCESS_KEY": "minioadmin",
        "S3_SECRET_KEY": "minioadmin",
        "S3_BUCKET": f"smoke-{uuid.uuid4().hex[:8]}",
        "S3_CREATE_BUCKET": "false",
        "LLM_MODEL": "",
        "IMAP_HOST": "",
        "GOOGLE_API_KEY": "",
        "ANTHROPIC_API_KEY": "",
    }
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            f"--port={port}",
        ],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    base = f"http://127.0.0.1:{port}"
    ready = False
    deadline = time.time() + 30
    while time.time() < deadline:
        time.sleep(0.3)
        try:
            with urllib.request.urlopen(f"{base}/health", timeout=1) as resp:
                if resp.status == 200:
                    ready = True
                    break
        except (urllib.error.URLError, TimeoutError, OSError):
            continue

    if not ready:
        proc.terminate()
        pytest.fail(f"uvicorn did not become ready in 30 s on port {port}")

    yield base

    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _run_smoke(base_url: str, email: str, password: str, timeout: int = 60):
    return subprocess.run(
        ["bash", str(SMOKE_SCRIPT), base_url, email],
        env={**os.environ, "SMOKE_PASSWORD": password},
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_correct_credentials_exit_0(smoke_base_url, smoke_creds):
    result = _run_smoke(smoke_base_url, smoke_creds["email"], smoke_creds["password"])
    assert result.returncode == 0, (
        f"smoke.sh exited {result.returncode}\n"
        f"stdout={result.stdout!r}\nstderr={result.stderr!r}"
    )


def test_wrong_password_exits_nonzero_and_names_login(smoke_base_url, smoke_creds):
    wrong = "wrong-password-xyz-" + uuid.uuid4().hex[:6]
    result = _run_smoke(smoke_base_url, smoke_creds["email"], wrong)
    assert result.returncode != 0
    output = result.stdout + result.stderr
    assert "login" in output.lower(), f"'login' not in output: {output!r}"
    assert wrong not in output, "Password must not appear in script output"


def test_unreachable_url_exits_nonzero_and_names_health():
    result = _run_smoke(
        "http://127.0.0.1:19999",
        "nobody@example.test",
        "irrelevant",
        timeout=30,
    )
    assert result.returncode != 0
    output = result.stdout + result.stderr
    assert "health" in output.lower(), f"'health' not in output: {output!r}"
