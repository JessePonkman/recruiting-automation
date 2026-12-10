"""
Step 2 – Root Dockerfile builds and runs correctly end-to-end.

Skipped unless DOCKER_E2E=1.  Uses the compose Postgres and MinIO, reached
from inside the container via host.docker.internal.  Creates a uniquely named
database and bucket, runs migrations and the user CLI through the image, starts
the container on a free port, and asserts /health, the SPA root, login, and the
CV-upload redirect.  Teardown drops the database, bucket, and container.
"""

import os
import secrets
import socket
import subprocess
import time
import uuid
from pathlib import Path

import boto3
import httpx
import pytest
from sqlalchemy import create_engine, text

WKDIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]
DOCKERFILE = WKDIR / "Dockerfile"

pytestmark = pytest.mark.skipif(
    not os.getenv("DOCKER_E2E"),
    reason="Set DOCKER_E2E=1 to run container end-to-end tests",
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_ADMIN_URL = "postgresql+psycopg://recruiting:recruiting@localhost:5432/postgres"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("", 0))
        return s.getsockname()[1]


def _minio_client():
    return boto3.client(
        "s3",
        endpoint_url="http://localhost:9000",
        aws_access_key_id="minioadmin",
        aws_secret_access_key="minioadmin",
        region_name="us-east-1",
    )


# ---------------------------------------------------------------------------
# Session-scoped fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def image_tag():
    if not DOCKERFILE.exists():
        pytest.fail(f"Dockerfile not found at {DOCKERFILE} – create it first")
    tag = f"recruiting-e2e-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        ["docker", "build", "-t", tag, str(WKDIR)],
        check=True,
        timeout=600,
    )
    yield tag
    subprocess.run(["docker", "rmi", "-f", tag], check=False, timeout=60)


@pytest.fixture(scope="session")
def e2e_db(image_tag):
    name = f"test_{uuid.uuid4().hex[:12]}"
    admin = create_engine(_ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    yield name
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture(scope="session")
def e2e_bucket(image_tag):
    name = f"e2e-{uuid.uuid4().hex[:12]}"
    client = _minio_client()
    client.create_bucket(Bucket=name)
    yield name
    for obj in client.list_objects_v2(Bucket=name).get("Contents", []):
        client.delete_object(Bucket=name, Key=obj["Key"])
    client.delete_bucket(Bucket=name)


@pytest.fixture(scope="session")
def e2e_jwt_secret():
    return secrets.token_urlsafe(32)


def _common_env_flags(e2e_db, e2e_bucket, e2e_jwt_secret):
    db_url = (
        f"postgresql://recruiting:recruiting"
        f"@host.docker.internal:5432/{e2e_db}?sslmode=disable"
    )
    return [
        "-e",
        f"DATABASE_URL={db_url}",
        "-e",
        f"JWT_SECRET={e2e_jwt_secret}",
        "-e",
        "S3_ENDPOINT_URL=http://host.docker.internal:9000",
        "-e",
        "S3_ACCESS_KEY=minioadmin",
        "-e",
        "S3_SECRET_KEY=minioadmin",
        "-e",
        f"S3_BUCKET={e2e_bucket}",
        "-e",
        "S3_CREATE_BUCKET=false",
        "-e",
        "LLM_MODEL=",
        "-e",
        "IMAP_HOST=",
        "-e",
        "GOOGLE_API_KEY=",
        "-e",
        "ANTHROPIC_API_KEY=",
    ]


@pytest.fixture(scope="session")
def e2e_user(image_tag, e2e_db, e2e_bucket, e2e_jwt_secret):
    """Run migrations and create a user through the image; return credentials."""
    flags = _common_env_flags(e2e_db, e2e_bucket, e2e_jwt_secret)
    host_flag = ["--add-host=host.docker.internal:host-gateway"]

    subprocess.run(
        ["docker", "run", "--rm"]
        + host_flag
        + flags
        + [image_tag, "alembic", "upgrade", "head"],
        check=True,
        timeout=120,
    )

    email = f"e2e-{uuid.uuid4().hex[:8]}@example.test"
    password = secrets.token_urlsafe(16)
    subprocess.run(
        ["docker", "run", "--rm", "-i"]
        + host_flag
        + flags
        + [image_tag, "python", "-m", "app.cli", "create_user", email],
        input=f"{password}\n{password}\n",
        text=True,
        check=True,
        timeout=60,
    )
    return {"email": email, "password": password}


@pytest.fixture(scope="session")
def container_client(image_tag, e2e_db, e2e_bucket, e2e_jwt_secret, e2e_user):
    """Start the container on a free port; yield httpx client and base URL."""
    port = _free_port()
    flags = _common_env_flags(e2e_db, e2e_bucket, e2e_jwt_secret)
    container_id = subprocess.check_output(
        [
            "docker",
            "run",
            "-d",
            "--add-host=host.docker.internal:host-gateway",
            "-p",
            f"{port}:8080",
            "-e",
            "PORT=8080",
        ]
        + flags
        + [image_tag],
        text=True,
        timeout=30,
    ).strip()

    base = f"http://localhost:{port}"
    deadline = time.time() + 60
    ready = False
    while time.time() < deadline:
        time.sleep(0.5)
        try:
            r = httpx.get(f"{base}/health", timeout=2)
            if r.status_code == 200:
                ready = True
                break
        except (httpx.HTTPError, OSError):
            continue

    if not ready:
        logs = subprocess.check_output(
            ["docker", "logs", container_id], text=True, timeout=10
        )
        subprocess.run(["docker", "rm", "-f", container_id], check=False)
        pytest.fail(f"Container did not become ready in 60 s. Logs:\n{logs}")

    yield {"base": base, "container_id": container_id}
    subprocess.run(["docker", "rm", "-f", container_id], check=False, timeout=30)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_health_returns_ok(container_client):
    r = httpx.get(f"{container_client['base']}/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_root_returns_spa_html(container_client):
    r = httpx.get(f"{container_client['base']}/")
    assert r.status_code == 200
    assert "text/html" in r.headers.get("content-type", "")
    assert '<div id="root">' in r.text


def test_login_returns_access_token(container_client, e2e_user):
    r = httpx.post(
        f"{container_client['base']}/auth/login",
        json={"email": e2e_user["email"], "password": e2e_user["password"]},
    )
    assert r.status_code == 200
    assert "access_token" in r.json()


def test_cv_upload_then_307_redirect(container_client, e2e_user):
    base = container_client["base"]
    token = httpx.post(
        f"{base}/auth/login",
        json={"email": e2e_user["email"], "password": e2e_user["password"]},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    pdf = b"%PDF-1.4\n" + uuid.uuid4().bytes + b"\n%%EOF\n"
    upload_r = httpx.post(
        f"{base}/api/candidates/bulk",
        files=[("cv", ("candidate.pdf", pdf, "application/pdf"))],
        headers=headers,
        timeout=30,
    )
    assert upload_r.status_code == 200, upload_r.text
    results = upload_r.json()["results"]
    assert results, "No candidates returned from bulk upload"
    candidate_id = results[0]["candidate_id"]

    cv_r = httpx.get(
        f"{base}/api/candidates/{candidate_id}/cv",
        headers=headers,
        follow_redirects=False,
    )
    assert cv_r.status_code == 307
