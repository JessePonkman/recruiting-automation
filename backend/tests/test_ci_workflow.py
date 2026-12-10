"""
Step 6 – .github/workflows/ci.yml.

Reads the workflow YAML as plain text and asserts the structural elements
the plan requires: pull_request trigger, compose startup, backend and
frontend check commands, absence of gcloud.
"""

from pathlib import Path

import pytest

WKDIR = Path(__file__).resolve().parents[2]
CI_WORKFLOW = WKDIR / ".github" / "workflows" / "ci.yml"


def _ci_text() -> str:
    if not CI_WORKFLOW.exists():
        pytest.fail(f"CI workflow not found at {CI_WORKFLOW}")
    return CI_WORKFLOW.read_text(encoding="utf-8")


def test_ci_workflow_exists():
    assert CI_WORKFLOW.exists(), f"CI workflow not found at {CI_WORKFLOW}"


def test_ci_has_pull_request_trigger():
    assert "pull_request" in _ci_text()


def test_ci_starts_compose_postgres_and_minio():
    text = _ci_text()
    assert "docker compose up" in text
    assert "postgres" in text
    assert "minio" in text


def test_ci_runs_backend_lint_and_tests():
    text = _ci_text()
    assert "ruff check" in text
    assert "ruff format" in text
    assert "pytest" in text


def test_ci_runs_frontend_typecheck_and_tests():
    text = _ci_text()
    assert "npm ci" in text
    assert "tsc --noEmit" in text
    assert "npm test" in text


def test_ci_has_no_gcloud():
    assert "gcloud" not in _ci_text()
