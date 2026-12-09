"""
Step 4 – scripts/deploy-gcp.sh.

Exercises the script as a subprocess with controlled env vars.  No real GCP,
Docker, or cloud resource is ever contacted; DRY_RUN=1 makes the script print
commands instead of running them.
"""

import os
import subprocess
from pathlib import Path

WKDIR = Path(__file__).resolve().parents[2]
DEPLOY_SCRIPT = WKDIR / "scripts" / "deploy-gcp.sh"

# The four required positional env-var inputs.
_REQUIRED_VARS = ["GCP_PROJECT", "GCP_REGION", "GCS_BUCKET", "AR_REPO"]

# The five secrets that must only be referenced via Secret Manager, never inlined.
_SECRET_NAMES = [
    "DATABASE_URL",
    "JWT_SECRET",
    "S3_ACCESS_KEY",
    "S3_SECRET_KEY",
    "GOOGLE_API_KEY",
]


def _clean_env(**overrides) -> dict:
    """Return an env without any deploy-specific or secret vars, then apply overrides."""
    blocked = set(_REQUIRED_VARS) | {
        "DRY_RUN",
        *_SECRET_NAMES,
        "ANTHROPIC_API_KEY",
        "LLM_MODEL",
        "DATABASE_URL",
    }
    env = {k: v for k, v in os.environ.items() if k not in blocked}
    env.update(overrides)
    return env


def _run(env: dict, timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(DEPLOY_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


# ---------------------------------------------------------------------------
# Missing required vars
# ---------------------------------------------------------------------------


def test_missing_required_vars_exits_2_and_lists_names():
    """With none of the required env vars set, the script must exit 2 and name each missing var."""
    result = _run(_clean_env())
    assert result.returncode == 2, (
        f"expected exit 2 for missing vars, got {result.returncode}\n"
        f"stdout={result.stdout!r}\nstderr={result.stderr!r}"
    )
    output = result.stdout + result.stderr
    for var in _REQUIRED_VARS:
        assert var in output, (
            f"{var!r} not mentioned in missing-vars message:\n{output}"
        )


# ---------------------------------------------------------------------------
# DRY_RUN behaviour
# ---------------------------------------------------------------------------


def test_dry_run_command_order_build_before_migrate_before_deploy():
    """build → migrate-execute → service deploy, all present and in order.
    Secret values must not appear anywhere in the output."""
    env = _clean_env(
        GCP_PROJECT="example-project",
        GCP_REGION="us-central1",
        GCS_BUCKET="example-bucket",
        AR_REPO="example-repo",
        DRY_RUN="1",
        JWT_SECRET="do-not-print-jwt",  # secret-scan: ignore
        DATABASE_URL="postgresql://u:do-not-print-db@h/d",
    )
    result = _run(env)
    assert result.returncode == 0, (
        f"DRY_RUN exited {result.returncode}\n"
        f"stdout={result.stdout!r}\nstderr={result.stderr!r}"
    )
    out = result.stdout + result.stderr

    build_pos = out.find("builds submit")
    migrate_pos = out.find("migrate")
    deploy_pos = out.find("run deploy")

    assert build_pos != -1, f"cloud build command not in DRY_RUN output:\n{out}"
    assert migrate_pos != -1, f"migrate job command not in DRY_RUN output:\n{out}"
    assert deploy_pos != -1, f"gcloud run deploy not in DRY_RUN output:\n{out}"
    assert build_pos < migrate_pos, "build must come before migrate"
    assert migrate_pos < deploy_pos, "migrate must come before service deploy"

    assert "do-not-print-jwt" not in out, (
        f"JWT_SECRET value leaked into DRY_RUN output:\n{out}"
    )
    assert "do-not-print-db" not in out, (
        f"DATABASE_URL password leaked into DRY_RUN output:\n{out}"
    )


def test_dry_run_all_five_secrets_as_sm_references():
    """Every secret must appear only as NAME=NAME:latest in --set-secrets, not as a raw value."""
    env = _clean_env(
        GCP_PROJECT="example-project",
        GCP_REGION="us-central1",
        GCS_BUCKET="example-bucket",
        AR_REPO="example-repo",
        DRY_RUN="1",
        JWT_SECRET="do-not-print-jwt",  # secret-scan: ignore
        DATABASE_URL="postgresql://u:do-not-print-db@h/d",
    )
    result = _run(env)
    assert result.returncode == 0, (
        f"DRY_RUN exited {result.returncode}\n"
        f"stdout={result.stdout!r}\nstderr={result.stderr!r}"
    )
    out = result.stdout + result.stderr

    for secret in _SECRET_NAMES:
        # e.g. DATABASE_URL=DATABASE_URL:latest
        assert f"{secret}={secret}:latest" in out, (
            f"Secret Manager reference for {secret!r} not found in DRY_RUN output:\n{out}"
        )


def test_dry_run_allow_unauthenticated_and_no_forbidden_flags():
    """--allow-unauthenticated present; none of --no-cpu-throttling, cloudsql, scheduler, app.worker."""
    env = _clean_env(
        GCP_PROJECT="example-project",
        GCP_REGION="us-central1",
        GCS_BUCKET="example-bucket",
        AR_REPO="example-repo",
        DRY_RUN="1",
    )
    result = _run(env)
    assert result.returncode == 0, (
        f"DRY_RUN exited {result.returncode}\n"
        f"stdout={result.stdout!r}\nstderr={result.stderr!r}"
    )
    out = result.stdout + result.stderr

    assert "--allow-unauthenticated" in out, f"--allow-unauthenticated missing:\n{out}"
    assert "--no-cpu-throttling" not in out
    assert "cloudsql" not in out
    assert "scheduler" not in out
    assert "app.worker" not in out


# NOTE: secret-leakage assertions are embedded in test_dry_run_command_order_build_before_migrate_before_deploy
# (which also uses fake_jwt / fake_db_pass and fails at the build_pos assertion in RED).
