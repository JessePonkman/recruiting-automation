import json
from contextlib import contextmanager

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DataError, IntegrityError

SHA_A = "a" * 64
SHA_B = "b" * 64


@contextmanager
def rejected(conn, exc):
    """The statement inside must fail with `exc`; the savepoint keeps the test transaction usable."""
    with pytest.raises(exc), conn.begin_nested():
        yield


def add_candidate(conn, email="ada@example.com", sha=SHA_A):
    return conn.execute(
        text(
            "INSERT INTO candidate (full_name, email, phone, cv_blob_key, cv_sha256, cv_kind, cv_uploaded_at) "
            "VALUES ('Ada', :email, '555-0100', 'blob/' || :sha, :sha, 'raw', now()) RETURNING id"
        ),
        {"email": email, "sha": sha},
    ).scalar_one()


def add_position(conn, title="Backend engineer"):
    config = json.dumps(
        {
            "weights": {"hard": 1, "soft": 1, "cultural": 1},
            "hard_floor": 50,
            "threshold": 60,
        }
    )
    return conn.execute(
        text(
            "INSERT INTO position (title, jd_text, values_profile, status, scoring_config) "
            "VALUES (:title, 'JD', 'Values', 'open', CAST(:config AS jsonb)) RETURNING id"
        ),
        {"title": title, "config": config},
    ).scalar_one()


def add_application(
    conn, candidate_id, position_id, stage="new", scoring_status="pending"
):
    conn.execute(
        text(
            "INSERT INTO application (candidate_id, position_id, source, stage, scoring_status) "
            "VALUES (:c, :p, 'manual', :stage, :status)"
        ),
        {"c": candidate_id, "p": position_id, "stage": stage, "status": scoring_status},
    )


def test_same_candidate_cannot_apply_twice_to_same_position(conn):
    candidate = add_candidate(conn)
    position = add_position(conn)
    add_application(conn, candidate, position)

    with rejected(conn, IntegrityError):
        add_application(conn, candidate, position)


def test_same_candidate_can_apply_to_another_position(conn):
    candidate = add_candidate(conn)
    add_application(conn, candidate, add_position(conn, "Backend engineer"))
    add_application(conn, candidate, add_position(conn, "Data engineer"))


def test_duplicate_cv_sha256_is_rejected(conn):
    add_candidate(conn, email="ada@example.com", sha=SHA_A)

    with rejected(conn, IntegrityError):
        add_candidate(conn, email="grace@example.com", sha=SHA_A)


def test_duplicate_email_is_rejected(conn):
    add_candidate(conn, email="ada@example.com", sha=SHA_A)

    with rejected(conn, IntegrityError):
        add_candidate(conn, email="ada@example.com", sha=SHA_B)


def test_invalid_stage_is_rejected(conn):
    candidate = add_candidate(conn)
    position = add_position(conn)

    with rejected(conn, DataError):
        add_application(conn, candidate, position, stage="hired-ish")


def test_invalid_scoring_status_is_rejected(conn):
    candidate = add_candidate(conn)
    position = add_position(conn)

    with rejected(conn, DataError):
        add_application(conn, candidate, position, scoring_status="maybe")


def test_candidate_with_applications_cannot_be_deleted(conn):
    candidate = add_candidate(conn)
    add_application(conn, candidate, add_position(conn))

    with rejected(conn, IntegrityError):
        conn.execute(text("DELETE FROM candidate WHERE id = :id"), {"id": candidate})


def test_position_with_applications_cannot_be_deleted(conn):
    position = add_position(conn)
    add_application(conn, add_candidate(conn), position)

    with rejected(conn, IntegrityError):
        conn.execute(text("DELETE FROM position WHERE id = :id"), {"id": position})


def test_candidate_without_applications_can_be_deleted(conn):
    candidate = add_candidate(conn)

    conn.execute(text("DELETE FROM candidate WHERE id = :id"), {"id": candidate})
