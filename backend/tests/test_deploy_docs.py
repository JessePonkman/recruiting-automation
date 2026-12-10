"""
Steps 5 & 7 – DEPLOY.md content and CLAUDE.md deploy-prod line.

All tests in this module are pure file reads; no external services are called.
"""

from pathlib import Path

import pytest

from app.config import Settings

WKDIR = Path(__file__).resolve().parents[2]
DEPLOY_MD = WKDIR / "DEPLOY.md"
CLAUDE_MD = WKDIR / "CLAUDE.md"

_EXPECTED_SECRETS = [
    "DATABASE_URL",
    "JWT_SECRET",
    "S3_ACCESS_KEY",
    "S3_SECRET_KEY",
    "GOOGLE_API_KEY",
]


# ---------------------------------------------------------------------------
# Shared fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def deploy_text():
    if not DEPLOY_MD.exists():
        pytest.fail(f"DEPLOY.md not found at {DEPLOY_MD}")
    return DEPLOY_MD.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# DEPLOY.md – Step 5
# ---------------------------------------------------------------------------


def test_deploy_md_exists():
    assert DEPLOY_MD.exists(), f"DEPLOY.md not found at {DEPLOY_MD}"


def test_deploy_md_contains_all_settings_fields(deploy_text):
    """Every Settings field must have a row in DEPLOY.md's env-var table."""
    for field in Settings.model_fields:
        assert field in deploy_text, f"Settings field {field!r} missing from DEPLOY.md"


def test_deploy_md_contains_all_secret_names(deploy_text):
    for secret in _EXPECTED_SECRETS:
        assert secret in deploy_text, f"Secret {secret!r} missing from DEPLOY.md"


def test_deploy_md_mentions_key_names(deploy_text):
    for name in (
        "scripts/deploy-gcp.sh",
        "scripts/smoke.sh",
        "us-central1",
        "Neon",
        "T20",
    ):
        assert name in deploy_text, f"{name!r} not found in DEPLOY.md"


def test_deploy_md_no_cloudsql_or_sqladmin(deploy_text):
    assert "cloudsql" not in deploy_text.lower(), "DEPLOY.md must not mention cloudsql"
    assert "sqladmin" not in deploy_text.lower(), "DEPLOY.md must not mention sqladmin"


# ---------------------------------------------------------------------------
# CLAUDE.md – Step 7
# ---------------------------------------------------------------------------


def test_claude_md_deploy_prod_references_script_not_todo():
    """The 'Deploy (prod)' line in CLAUDE.md must reference scripts/deploy-gcp.sh and drop the TODO."""
    text = CLAUDE_MD.read_text(encoding="utf-8")
    for line in text.splitlines():
        if "Deploy (prod)" in line:
            assert "scripts/deploy-gcp.sh" in line, (
                f"Deploy (prod) line does not reference scripts/deploy-gcp.sh: {line!r}"
            )
            assert "TODO" not in line, f"Deploy (prod) line still says TODO: {line!r}"
            return
    pytest.fail("No 'Deploy (prod)' line found in CLAUDE.md")
