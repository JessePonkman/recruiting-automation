import io
import os
import secrets
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.cli import main
from app.models import User

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _create_user(engine, monkeypatch, email, password_lines):
    """Call the CLI's main() in-process on the temp database; passwords arrive on (non-TTY) stdin."""
    monkeypatch.setattr(
        sys, "stdin", io.StringIO("".join(f"{line}\n" for line in password_lines))
    )
    return main(["create_user", email], session_factory=sessionmaker(engine))


def test_cli_without_a_command_is_a_usage_error():
    with pytest.raises(SystemExit) as exit_info:
        main([])

    assert exit_info.value.code == 2


def _user_row(engine, email):
    with Session(engine) as session:
        return session.execute(
            select(User).where(User.email == email)
        ).scalar_one_or_none()


def test_create_user_stores_argon2_hash_never_the_password(
    migrated_engine, monkeypatch, capsys
):
    email = f"hr-{uuid.uuid4().hex[:8]}@example.com"
    password = secrets.token_urlsafe(16)

    code = _create_user(migrated_engine, monkeypatch, email, [password, password])

    output = capsys.readouterr()
    assert code == 0
    row = _user_row(migrated_engine, email)
    assert row is not None, "no user row was written"
    assert row.password_hash.startswith("$argon2")
    assert password not in row.password_hash
    assert password not in output.out + output.err


def test_create_user_normalises_email(migrated_engine, monkeypatch):
    local = uuid.uuid4().hex[:8]

    code = _create_user(
        migrated_engine,
        monkeypatch,
        f"  Mixed.{local}@Example.COM ",
        ["pw-one", "pw-one"],
    )

    assert code == 0
    assert _user_row(migrated_engine, f"mixed.{local}@example.com") is not None


def test_create_user_refuses_mismatched_passwords(migrated_engine, monkeypatch):
    control = f"control-{uuid.uuid4().hex[:8]}@example.com"
    assert (
        _create_user(migrated_engine, monkeypatch, control, ["same-pw", "same-pw"]) == 0
    )
    email = f"mismatch-{uuid.uuid4().hex[:8]}@example.com"

    code = _create_user(
        migrated_engine, monkeypatch, email, ["first-pass", "second-pass"]
    )

    assert code != 0
    assert _user_row(migrated_engine, email) is None


def test_create_user_refuses_existing_email_and_keeps_old_hash(
    migrated_engine, monkeypatch
):
    email = f"dup-{uuid.uuid4().hex[:8]}@example.com"
    assert (
        _create_user(
            migrated_engine, monkeypatch, email, ["original-pw", "original-pw"]
        )
        == 0
    )
    old_hash = _user_row(migrated_engine, email).password_hash

    code = _create_user(
        migrated_engine, monkeypatch, email, ["replacement-pw", "replacement-pw"]
    )

    assert code != 0
    assert _user_row(migrated_engine, email).password_hash == old_hash
    assert PasswordHasher().verify(old_hash, "original-pw")


def test_python_m_app_cli_entrypoint_creates_user(migrated_engine):
    """Smoke test of the real entrypoint: a subprocess reads DATABASE_URL and the piped password."""
    email = f"entry-{uuid.uuid4().hex[:8]}@example.com"
    password = secrets.token_urlsafe(16)
    env = {
        **os.environ,
        "DATABASE_URL": migrated_engine.url.render_as_string(hide_password=False),
    }

    result = subprocess.run(
        [sys.executable, "-m", "app.cli", "create_user", email],
        cwd=BACKEND_DIR,
        env=env,
        input=f"{password}\n{password}\n",
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert _user_row(migrated_engine, email) is not None
    assert password not in result.stdout + result.stderr


@pytest.mark.parametrize("lines", [["", ""], []], ids=["enter-twice", "eof"])
def test_create_user_refuses_empty_password(
    migrated_engine, monkeypatch, capsys, lines
):
    email = f"empty-{uuid.uuid4().hex[:8]}@example.com"

    code = _create_user(migrated_engine, monkeypatch, email, lines)

    assert code == 1
    assert "Password must not be empty" in capsys.readouterr().err
    assert _user_row(migrated_engine, email) is None
