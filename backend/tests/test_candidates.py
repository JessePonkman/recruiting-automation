import hashlib
import io
import threading
import time
import uuid
import zipfile

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import storage
from app.auth import create_access_token
from app.config import Settings
from app.db import get_db
from app.main import create_app
from app.models import Application, Candidate, StageEvent, User
from app.routers.candidates import get_storage
from app.storage import BlobStorage

MAX_BYTES = 10 * 1024 * 1024
PDF = b"%PDF-1.4\n" + b"0" * 64 + b"\n%%EOF\n"


def make_docx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document/>")
    return buf.getvalue()


def unique_pdf() -> bytes:
    return PDF + uuid.uuid4().hex.encode()


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-secret-for-candidates")


@pytest.fixture
def blobs(monkeypatch):
    """In-memory stand-in for the S3 adapter, patched at the BlobStorage boundary."""
    store: dict[str, bytes] = {}

    def fake_init(self, settings, client=None):
        pass

    def fake_put(self, key, data, content_type):
        store[key] = data

    def fake_get(self, key):
        return store[key]

    def fake_presigned(self, key, ttl):
        return f"https://storage.test/{key}?ttl={ttl}"

    monkeypatch.setattr(storage.BlobStorage, "__init__", fake_init)
    monkeypatch.setattr(storage.BlobStorage, "put", fake_put)
    monkeypatch.setattr(storage.BlobStorage, "get", fake_get)
    monkeypatch.setattr(storage.BlobStorage, "presigned_url", fake_presigned)
    return store


@pytest.fixture
def client(migrated_engine, blobs):
    app = create_app()

    def _get_db():
        with Session(migrated_engine) as session:
            yield session

    app.dependency_overrides[get_db] = _get_db
    return TestClient(app)


@pytest.fixture
def auth(migrated_engine):
    with Session(migrated_engine) as session:
        user = User(email=f"hr-{uuid.uuid4().hex[:10]}@example.com", password_hash="x")
        session.add(user)
        session.commit()
        user_id = user.id
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


@pytest.fixture
def db(migrated_engine):
    with Session(migrated_engine) as session:
        yield session


def upload(client, auth, filename="cv.pdf", content=None, **fields):
    if content is None:
        content = unique_pdf()
    return client.post(
        "/api/candidates",
        headers=auth,
        files={"cv": (filename, content, "application/octet-stream")},
        data=fields,
    )


def candidate_count(db) -> int:
    return db.scalar(select(func.count(Candidate.id)))


# AC1: valid PDF/DOCX creates a candidate and the blob exists at cv_blob_key.


def test_pdf_upload_creates_candidate_and_stores_blob(client, auth, blobs, db):
    content = unique_pdf()

    r = upload(client, auth, content=content, full_name="Ada Lovelace")

    assert r.status_code == 201
    candidate = db.get(Candidate, r.json()["id"])
    assert candidate.full_name == "Ada Lovelace"
    assert candidate.cv_kind == "raw"
    assert candidate.cv_uploaded_at is not None
    assert blobs[candidate.cv_blob_key] == content


def test_docx_upload_creates_candidate_and_stores_blob(client, auth, blobs, db):
    content = make_docx()

    r = upload(client, auth, content=content, filename="cv.docx")

    assert r.status_code == 201
    candidate = db.get(Candidate, r.json()["id"])
    assert blobs[candidate.cv_blob_key] == content


def test_cv_sha256_is_the_hash_of_the_stored_bytes(client, auth, db):
    content = unique_pdf()

    r = upload(client, auth, content=content)

    assert (
        db.get(Candidate, r.json()["id"]).cv_sha256
        == hashlib.sha256(content).hexdigest()
    )


def test_optional_fields_may_be_omitted(client, auth):
    r = upload(client, auth)

    assert r.status_code == 201
    assert r.json()["email"] is None
    assert r.json()["linkedin_url"] is None


# AC2: wrong type (by content), empty, or over 10 MB is a 4xx and creates nothing.


def test_text_named_pdf_is_rejected_by_content(client, auth, db):
    before = candidate_count(db)

    r = upload(
        client, auth, content=b"just some plain text, not a pdf", filename="cv.pdf"
    )

    assert r.status_code == 415
    assert candidate_count(db) == before


def test_empty_file_is_rejected(client, auth, db):
    before = candidate_count(db)

    r = upload(client, auth, content=b"")

    assert r.status_code == 422
    assert candidate_count(db) == before


def test_file_over_10_mb_is_rejected(client, auth, db):
    before = candidate_count(db)

    r = upload(client, auth, content=PDF + b"0" * (MAX_BYTES + 1 - len(PDF)))

    assert r.status_code == 413
    assert candidate_count(db) == before


def test_file_of_exactly_10_mb_is_accepted(client, auth):
    r = upload(client, auth, content=PDF + b"0" * (MAX_BYTES - len(PDF)))

    assert r.status_code == 201


# Normalization.


def test_email_and_linkedin_are_normalized(client, auth):
    r = upload(
        client,
        auth,
        email="  Jane.Doe@Example.COM ",
        linkedin_url="https://www.linkedin.com/in/jane-doe/?trk=public_profile",
    )

    assert r.status_code == 201
    assert r.json()["email"] == "jane.doe@example.com"
    assert r.json()["linkedin_url"] == "https://www.linkedin.com/in/jane-doe"


# AC3: dedupe on sha256, email and linkedin returns 409 with the existing id and creates nothing.


def test_reupload_of_same_file_returns_409_with_existing_id(client, auth, db):
    content = unique_pdf()
    first = upload(client, auth, content=content)
    before = candidate_count(db)

    second = upload(client, auth, content=content)

    assert second.status_code == 409
    assert second.json()["detail"]["candidate_id"] == first.json()["id"]
    assert candidate_count(db) == before


def test_new_file_with_existing_email_returns_409(client, auth, db):
    first = upload(client, auth, email="dup-mail@example.com")
    before = candidate_count(db)

    second = upload(client, auth, email="  DUP-Mail@example.com ")

    assert second.status_code == 409
    assert second.json()["detail"]["candidate_id"] == first.json()["id"]
    assert candidate_count(db) == before


def test_new_file_with_existing_linkedin_returns_409(client, auth, db):
    profile = f"https://www.linkedin.com/in/dup-{uuid.uuid4().hex[:8]}"
    first = upload(client, auth, linkedin_url=profile)
    before = candidate_count(db)

    second = upload(client, auth, linkedin_url=profile + "/?ref=mail")

    assert second.status_code == 409
    assert second.json()["detail"]["candidate_id"] == first.json()["id"]
    assert candidate_count(db) == before


# GET endpoints.


def test_get_candidate_returns_it(client, auth):
    created = upload(client, auth, full_name="Grace Hopper").json()

    r = client.get(f"/api/candidates/{created['id']}", headers=auth)

    assert r.status_code == 200
    assert r.json()["full_name"] == "Grace Hopper"


def test_get_unknown_candidate_is_404(client, auth):
    existing = upload(client, auth).json()["id"]

    found = client.get(f"/api/candidates/{existing}", headers=auth)
    missing = client.get("/api/candidates/2147483646", headers=auth)

    assert found.status_code == 200
    assert missing.status_code == 404


def test_list_paginates_and_searches_by_name(client, auth):
    token = uuid.uuid4().hex[:10]
    for i in range(3):
        upload(client, auth, full_name=f"Searchable {token} {i}")

    page1 = client.get("/api/candidates", headers=auth, params={"q": token, "limit": 2})
    page2 = client.get(
        "/api/candidates", headers=auth, params={"q": token, "limit": 2, "offset": 2}
    )
    upper = client.get("/api/candidates", headers=auth, params={"q": token.upper()})

    assert page1.status_code == 200
    assert page1.json()["total"] == 3
    assert len(page1.json()["items"]) == 2
    assert len(page2.json()["items"]) == 1
    assert len(upper.json()["items"]) == 3


def test_list_without_query_uses_first_page_defaults(client, auth):
    upload(client, auth)

    r = client.get("/api/candidates", headers=auth)

    assert r.status_code == 200
    assert r.json()["limit"] == 20
    assert r.json()["offset"] == 0
    assert 1 <= len(r.json()["items"]) <= 20
    assert r.json()["total"] >= len(r.json()["items"])


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
def test_list_rejects_paging_out_of_range(client, auth, params):
    r = client.get("/api/candidates", headers=auth, params=params)

    assert r.status_code == 422


def test_list_accepts_paging_bounds(client, auth):
    low = client.get("/api/candidates", headers=auth, params={"limit": 1, "offset": 0})
    high = client.get("/api/candidates", headers=auth, params={"limit": 100})

    assert low.status_code == 200
    assert high.status_code == 200


def test_list_searches_by_email(client, auth):
    token = uuid.uuid4().hex[:10]
    upload(client, auth, email=f"{token}@example.com")

    r = client.get("/api/candidates", headers=auth, params={"q": token})

    assert r.json()["total"] == 1


def test_cv_endpoint_redirects_to_presigned_url(client, auth):
    created = upload(client, auth).json()

    r = client.get(
        f"/api/candidates/{created['id']}/cv", headers=auth, follow_redirects=False
    )

    assert r.status_code in (302, 307)
    assert r.headers["location"].startswith("https://storage.test/cv/")


def test_cv_endpoint_for_unknown_candidate_is_404(client, auth):
    existing = upload(client, auth).json()["id"]

    found = client.get(
        f"/api/candidates/{existing}/cv", headers=auth, follow_redirects=False
    )
    missing = client.get(
        "/api/candidates/2147483646/cv", headers=auth, follow_redirects=False
    )

    assert found.status_code in (302, 307)
    assert missing.status_code == 404


# AC4: every endpoint requires auth.


@pytest.mark.parametrize(
    "method, path",
    [
        ("post", "/api/candidates"),
        ("get", "/api/candidates"),
        ("get", "/api/candidates/1"),
        ("get", "/api/candidates/1/cv"),
        ("post", "/api/candidates/bulk"),
        ("put", "/api/candidates/1"),
    ],
)
def test_endpoints_reject_missing_token(client, method, path):
    r = getattr(client, method)(path)

    assert r.status_code == 401


# T06 bulk upload: POST /api/candidates/bulk, one result per file.


def upload_bulk(client, auth, files: list[tuple[str, bytes]]):
    return client.post(
        "/api/candidates/bulk",
        headers=auth,
        files=[
            ("cv", (name, content, "application/octet-stream"))
            for name, content in files
        ],
    )


def test_bulk_reports_created_duplicate_and_error_in_input_order(
    client, auth, blobs, db
):
    known = unique_pdf()
    existing = upload(client, auth, content=known).json()["id"]
    fresh = unique_pdf()

    r = upload_bulk(
        client,
        auth,
        [("new.pdf", fresh), ("again.pdf", known), ("notes.pdf", b"plain text")],
    )

    assert r.status_code == 200
    results = r.json()["results"]
    assert [item["status"] for item in results] == ["created", "duplicate", "error"]
    assert results[1]["candidate_id"] == existing
    assert blobs[db.get(Candidate, results[0]["candidate_id"]).cv_blob_key] == fresh
    assert results[2]["reason"]


def test_bulk_duplicate_of_a_file_earlier_in_the_same_batch(client, auth):
    content = unique_pdf()

    r = upload_bulk(client, auth, [("a.pdf", content), ("b.pdf", content)])

    results = r.json()["results"]
    assert [item["status"] for item in results] == ["created", "duplicate"]
    assert results[1]["candidate_id"] == results[0]["candidate_id"]


def test_bulk_bad_file_does_not_stop_later_files(client, auth):
    r = upload_bulk(client, auth, [("empty.pdf", b""), ("ok.pdf", unique_pdf())])

    assert r.status_code == 200
    assert [item["status"] for item in r.json()["results"]] == ["error", "created"]


def test_bulk_accepts_exactly_50_files(client, auth, db):
    files = [(f"cv-{i}.pdf", unique_pdf()) for i in range(50)]

    r = upload_bulk(client, auth, files)

    assert r.status_code == 200
    assert len(r.json()["results"]) == 50


def test_bulk_rejects_more_than_50_files_and_creates_nothing(client, auth, db):
    before = candidate_count(db)
    files = [(f"cv-{i}.pdf", unique_pdf()) for i in range(51)]

    r = upload_bulk(client, auth, files)

    assert r.status_code == 413
    assert candidate_count(db) == before


# Edit: PUT /api/candidates/{id} (full replace).


def uid() -> str:
    return uuid.uuid4().hex[:10]


def edit_body(**overrides):
    body = {"full_name": "", "email": "", "phone": "", "linkedin_url": ""}
    return {**body, **overrides}


def test_put_replaces_fields_and_normalizes_email_and_linkedin(client, auth):
    n = uid()
    created = upload(
        client, auth, full_name="Old Name", email=f"old-{n}@example.com"
    ).json()

    r = client.put(
        f"/api/candidates/{created['id']}",
        headers=auth,
        json={
            "full_name": "  Ada L  ",
            "email": f"  ADA-{n}@Example.COM ",
            "phone": " +44 1 ",
            "linkedin_url": f"https://www.linkedin.com/in/ada-{n}/?trk=1",
        },
    )

    expected = {
        "full_name": "Ada L",
        "email": f"ada-{n}@example.com",
        "phone": "+44 1",
        "linkedin_url": f"https://www.linkedin.com/in/ada-{n}",
    }
    assert r.status_code == 200
    assert r.json()["id"] == created["id"]
    assert {k: r.json()[k] for k in expected} == expected
    assert r.json()["cv_sha256"] == created["cv_sha256"]
    assert r.json()["cv_uploaded_at"] == created["cv_uploaded_at"]
    got = client.get(f"/api/candidates/{created['id']}", headers=auth).json()
    assert {k: got[k] for k in expected} == expected


def test_put_with_blank_email_and_linkedin_stores_null(client, auth):
    n = uid()
    created = upload(
        client,
        auth,
        email=f"blank-{n}@example.com",
        linkedin_url=f"https://www.linkedin.com/in/blank-{n}",
    ).json()

    r = client.put(
        f"/api/candidates/{created['id']}", headers=auth, json=edit_body(full_name="X")
    )

    assert r.status_code == 200
    assert r.json()["email"] is None
    assert r.json()["linkedin_url"] is None
    got = client.get(f"/api/candidates/{created['id']}", headers=auth).json()
    assert got["email"] is None and got["linkedin_url"] is None


def test_put_unknown_candidate_is_404(client, auth):
    r = client.put("/api/candidates/2147483646", headers=auth, json=edit_body())

    assert r.status_code == 404
    assert r.json()["detail"] == "Candidate not found"


def test_put_with_non_string_field_is_422_and_changes_nothing(client, auth):
    n = uid()
    created = upload(client, auth, email=f"keep-{n}@example.com").json()

    r = client.put(
        f"/api/candidates/{created['id']}", headers=auth, json=edit_body(email=5)
    )

    assert r.status_code == 422
    got = client.get(f"/api/candidates/{created['id']}", headers=auth).json()
    assert got["email"] == f"keep-{n}@example.com"


def test_put_with_another_candidates_email_is_409_and_changes_nothing(client, auth):
    n = uid()
    a = upload(client, auth, email=f"a-{n}@example.com").json()
    b = upload(client, auth, full_name="Bee", email=f"b-{n}@example.com").json()

    r = client.put(
        f"/api/candidates/{b['id']}",
        headers=auth,
        json=edit_body(full_name="Changed", email=f"  A-{n}@Example.com "),
    )

    assert r.status_code == 409
    assert r.json()["detail"] == {
        "message": "Candidate already exists",
        "candidate_id": a["id"],
    }
    got = client.get(f"/api/candidates/{b['id']}", headers=auth).json()
    assert got["email"] == f"b-{n}@example.com"
    assert got["full_name"] == "Bee"


def test_put_with_another_candidates_linkedin_is_409_and_changes_nothing(client, auth):
    n = uid()
    profile = f"https://www.linkedin.com/in/a-{n}"
    a = upload(client, auth, linkedin_url=profile).json()
    b = upload(client, auth, linkedin_url=f"https://www.linkedin.com/in/b-{n}").json()

    r = client.put(
        f"/api/candidates/{b['id']}",
        headers=auth,
        json=edit_body(linkedin_url=profile + "/?ref=x"),
    )

    assert r.status_code == 409
    assert r.json()["detail"]["candidate_id"] == a["id"]
    got = client.get(f"/api/candidates/{b['id']}", headers=auth).json()
    assert got["linkedin_url"] == f"https://www.linkedin.com/in/b-{n}"


def test_put_with_own_email_in_other_case_is_not_a_collision(client, auth):
    n = uid()
    a = upload(client, auth, email=f"own-{n}@example.com").json()

    r = client.put(
        f"/api/candidates/{a['id']}",
        headers=auth,
        json=edit_body(email=f"OWN-{n}@example.com"),
    )

    assert r.status_code == 200
    assert r.json()["email"] == f"own-{n}@example.com"


def test_two_candidates_may_both_be_cleared_to_blank_email_and_linkedin(client, auth):
    n = uid()
    a = upload(client, auth, email=f"x-{n}@example.com").json()
    b = upload(client, auth, email=f"y-{n}@example.com").json()

    ra = client.put(f"/api/candidates/{a['id']}", headers=auth, json=edit_body())
    rb = client.put(f"/api/candidates/{b['id']}", headers=auth, json=edit_body())

    assert ra.status_code == 200
    assert rb.status_code == 200


# ---------------------------------------------------------------------------
# DELETE /api/candidates/{id} – steps 1-5
# ---------------------------------------------------------------------------

_CANDIDATE_KEYS = {
    "id",
    "full_name",
    "email",
    "phone",
    "linkedin_url",
    "cv_sha256",
    "cv_uploaded_at",
}


def _make_position(client, auth) -> int:
    """Create a position via the API and return its id."""
    r = client.post(
        "/api/positions",
        json={"title": f"SWE-{uuid.uuid4().hex[:6]}", "jd_text": "Write great code."},
        headers=auth,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _make_application(
    engine, candidate_id: int, position_id: int, scoring_status: str = "done"
) -> int:
    """Insert an application row directly and return its id."""
    with Session(engine) as s:
        app = Application(
            candidate_id=candidate_id,
            position_id=position_id,
            source="manual",
            stage="new",
            scoring_status=scoring_status,
        )
        s.add(app)
        s.commit()
        return app.id


def _make_stage_event(engine, application_id: int) -> int:
    """Insert a creation stage_event and return its id."""
    with Session(engine) as s:
        evt = StageEvent(application_id=application_id, from_stage=None, to_stage="new")
        s.add(evt)
        s.commit()
        return evt.id


# ---- Step 1: happy path ----


def test_delete_candidate_removes_rows_and_returns_candidate_json(
    client, auth, blobs, migrated_engine
):
    """Step 1: DELETE removes the candidate, all its applications and their stage_events in one shot.
    Returns 200 with the candidate JSON captured before the delete.
    Bystander candidate/application/events are untouched."""
    target = upload(client, auth, full_name="Alice Target").json()
    bystander = upload(client, auth, full_name="Bob Bystander").json()

    pos1_id = _make_position(client, auth)
    pos2_id = _make_position(client, auth)

    app1_id = _make_application(migrated_engine, target["id"], pos1_id)
    app2_id = _make_application(migrated_engine, target["id"], pos2_id)
    bystander_app_id = _make_application(migrated_engine, bystander["id"], pos1_id)

    _make_stage_event(migrated_engine, app1_id)
    _make_stage_event(migrated_engine, app2_id)
    _make_stage_event(migrated_engine, bystander_app_id)

    r = client.delete(f"/api/candidates/{target['id']}", headers=auth)

    assert r.status_code == 200
    body = r.json()
    # Response body is the candidate JSON that existed before delete
    assert body["id"] == target["id"]
    assert body["full_name"] == "Alice Target"
    assert set(body.keys()) == _CANDIDATE_KEYS

    # Candidate is gone
    assert (
        client.get(f"/api/candidates/{target['id']}", headers=auth).status_code == 404
    )

    # Applications are gone
    with Session(migrated_engine) as s:
        assert s.get(Application, app1_id) is None
        assert s.get(Application, app2_id) is None
        # Stage events are gone
        assert (
            s.scalars(
                select(StageEvent).where(StageEvent.application_id == app1_id)
            ).first()
            is None
        )
        assert (
            s.scalars(
                select(StageEvent).where(StageEvent.application_id == app2_id)
            ).first()
            is None
        )

    # Bystander is fully intact
    assert (
        client.get(f"/api/candidates/{bystander['id']}", headers=auth).status_code
        == 200
    )
    with Session(migrated_engine) as s:
        assert s.get(Application, bystander_app_id) is not None
        assert (
            s.scalars(
                select(StageEvent).where(StageEvent.application_id == bystander_app_id)
            ).first()
            is not None
        )


def test_delete_candidate_response_has_exactly_candidate_keys(client, auth, blobs):
    """Step 1: Response has exactly the same 7 keys as GET /api/candidates/{id}."""
    created = upload(client, auth, full_name="Shape Check").json()

    r = client.delete(f"/api/candidates/{created['id']}", headers=auth)

    assert r.status_code == 200
    assert set(r.json().keys()) == _CANDIDATE_KEYS


# ---- Step 2: edge cases ----


def test_delete_candidate_unknown_id_returns_404(client, auth):
    """Step 2: DELETE on a non-existent id returns 404 'Candidate not found'."""
    r = client.delete("/api/candidates/2147483646", headers=auth)

    assert r.status_code == 404
    assert r.json()["detail"] == "Candidate not found"


def test_delete_candidate_requires_auth(client):
    """Step 2: DELETE without a token returns 401."""
    r = client.delete("/api/candidates/1")

    assert r.status_code == 401


def test_delete_candidate_with_zero_applications_returns_200(client, auth, blobs):
    """Step 2: A candidate with no applications can be deleted successfully."""
    created = upload(client, auth, full_name="No Apps").json()

    r = client.delete(f"/api/candidates/{created['id']}", headers=auth)

    assert r.status_code == 200
    assert r.json()["id"] == created["id"]
    assert (
        client.get(f"/api/candidates/{created['id']}", headers=auth).status_code == 404
    )


# ---- Step 3: scoring guard ----


def test_delete_candidate_refused_while_any_app_running_returns_409(
    client, auth, blobs, migrated_engine
):
    """Step 3: 409 when any application has scoring_status 'running'; nothing is deleted."""
    candidate = upload(client, auth, full_name="Guard Test").json()
    pos_id = _make_position(client, auth)
    app_id = _make_application(
        migrated_engine, candidate["id"], pos_id, scoring_status="running"
    )

    r = client.delete(f"/api/candidates/{candidate['id']}", headers=auth)

    assert r.status_code == 409
    assert r.json()["detail"] == "Cannot delete while scoring is running"
    # Nothing deleted
    assert (
        client.get(f"/api/candidates/{candidate['id']}", headers=auth).status_code
        == 200
    )
    with Session(migrated_engine) as s:
        assert s.get(Application, app_id) is not None


def test_delete_candidate_allowed_while_apps_pending(
    client, auth, blobs, migrated_engine
):
    """Step 3: pending scoring_status is allowed; delete succeeds."""
    candidate = upload(client, auth, full_name="Pending OK").json()
    pos_id = _make_position(client, auth)
    _make_application(
        migrated_engine, candidate["id"], pos_id, scoring_status="pending"
    )

    r = client.delete(f"/api/candidates/{candidate['id']}", headers=auth)

    assert r.status_code == 200


def test_delete_candidate_lock_blocks_until_lock_released(
    client, auth, blobs, migrated_engine
):
    """Step 3 (Lessons): DELETE must acquire FOR UPDATE locks on application rows.
    A competitor holds the lock and writes scoring_status=running (uncommitted).
    DELETE must block until the competitor commits; it then reads running and returns 409.
    Without with_for_update, DELETE sees stale pending and returns 200 instead."""
    candidate = upload(client, auth, full_name="Lock Candidate").json()
    cid = candidate["id"]
    pos_id = _make_position(client, auth)
    app_id = _make_application(migrated_engine, cid, pos_id, scoring_status="pending")

    response: dict = {}

    def do_delete():
        response["r"] = client.delete(f"/api/candidates/{cid}", headers=auth)

    with Session(migrated_engine) as holder:
        # Acquire lock and change scoring_status to running (not committed)
        app_row = holder.execute(
            select(Application).where(Application.id == app_id).with_for_update()
        ).scalar_one()
        app_row.scoring_status = "running"

        thread = threading.Thread(target=do_delete)
        thread.start()

        try:
            deadline = time.monotonic() + 15
            # Poll from AUTOCOMMIT connection – a regular transaction sees a snapshot
            with migrated_engine.connect().execution_options(
                isolation_level="AUTOCOMMIT"
            ) as probe:
                while not probe.execute(
                    text(
                        "SELECT 1 FROM pg_stat_activity "
                        "WHERE wait_event_type = 'Lock' "
                        "AND datname = current_database()"
                    )
                ).first():
                    assert time.monotonic() < deadline, (
                        "DELETE never blocked on the row lock"
                    )
                    if not thread.is_alive():
                        break  # DELETE returned immediately (no lock acquired)
                    time.sleep(0.02)
        finally:
            holder.commit()  # release lock and commit scoring_status=running
            thread.join(timeout=15)

    # DELETE acquired the lock, saw running status, and returned 409
    assert response["r"].status_code == 409
    with Session(migrated_engine) as s:
        assert s.get(Application, app_id) is not None


# ---- Step 4: re-upload after delete ----


def test_delete_candidate_then_reupload_returns_201_not_409(client, auth, blobs):
    """Step 4: After DELETE, re-posting the same CV/email/linkedin creates a new candidate, not 409."""
    content = unique_pdf()
    email = f"reupload-{uuid.uuid4().hex[:8]}@example.com"
    linkedin = f"https://www.linkedin.com/in/reupload-{uuid.uuid4().hex[:8]}"

    r1 = upload(client, auth, content=content, email=email, linkedin_url=linkedin)
    assert r1.status_code == 201
    old_id = r1.json()["id"]

    del_r = client.delete(f"/api/candidates/{old_id}", headers=auth)
    assert del_r.status_code == 200  # guard: delete succeeded

    r2 = upload(client, auth, content=content, email=email, linkedin_url=linkedin)

    assert r2.status_code == 201
    assert r2.json()["id"] != old_id


# ---- Step 5: CV blob deleted after commit ----


class _FakeS3WithDelete:
    """Minimal fake S3 client that also supports delete_object."""

    def __init__(self):
        self.objects: dict[tuple[str, str], bytes] = {}
        self.deleted: list[str] = []

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[(Bucket, Key)] = Body

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "missing"}}, "GetObject"
            )
        data = self.objects[(Bucket, Key)]
        return {"Body": type("_B", (), {"read": lambda s: data})()}

    def delete_object(self, Bucket, Key):
        self.objects.pop((Bucket, Key), None)
        self.deleted.append(Key)

    def generate_presigned_url(self, ClientMethod, Params, ExpiresIn):
        return (
            f"https://fake.test/{Params['Bucket']}/{Params['Key']}?expires={ExpiresIn}"
        )

    def head_bucket(self, Bucket):
        pass


@pytest.fixture
def client_with_storage_override(migrated_engine, jwt_secret):
    """Client whose get_storage is overridden via dependency_overrides (not monkeypatched class),
    per the Lessons rule about @lru_cache.  Returns (TestClient, _FakeS3WithDelete)."""
    fake_s3 = _FakeS3WithDelete()
    fake_settings = Settings(S3_BUCKET="testbucket")
    fake_storage = BlobStorage(fake_settings, client=fake_s3)

    app = create_app()

    def _get_db():
        with Session(migrated_engine) as session:
            yield session

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_storage] = lambda: fake_storage

    return TestClient(app), fake_s3


def test_delete_candidate_removes_cv_blob_after_commit(
    client_with_storage_override, auth, migrated_engine
):
    """Step 5: After a successful DELETE, the candidate's cv_blob_key is deleted from storage.
    The blob is removed only after the database commit, so a failed commit would not lose the CV."""
    tc, fake_s3 = client_with_storage_override

    # Upload a candidate (puts the blob into fake_s3.objects)
    content = unique_pdf()
    r = tc.post(
        "/api/candidates",
        headers=auth,
        files={"cv": ("cv.pdf", content, "application/octet-stream")},
    )
    assert r.status_code == 201
    cid = r.json()["id"]

    # Confirm the blob is in storage before delete
    with Session(migrated_engine) as s:
        blob_key = s.get(Candidate, cid).cv_blob_key
    assert ("testbucket", blob_key) in fake_s3.objects

    r_del = tc.delete(f"/api/candidates/{cid}", headers=auth)

    assert r_del.status_code == 200
    # Blob key was deleted from storage
    assert blob_key in fake_s3.deleted
    assert ("testbucket", blob_key) not in fake_s3.objects


def test_delete_candidate_blocks_while_candidate_row_is_locked(
    client, auth, blobs, migrated_engine
):
    """DELETE locks the candidate row before it reads applications.
    A transaction holding that row inserts a running application and commits only after DELETE is waiting.
    DELETE then sees running and returns 409. Without the candidate lock it would miss that row and
    try to delete the candidate out from under the new application."""
    candidate = upload(client, auth, full_name="Candidate Row Lock").json()
    cid = candidate["id"]
    pos_id = _make_position(client, auth)
    response: dict = {}

    def do_delete():
        try:
            response["r"] = client.delete(f"/api/candidates/{cid}", headers=auth)
        except Exception as exc:  # noqa: BLE001 — the worker thread must record any failure
            response["exc"] = exc

    saw_wait = False
    with Session(migrated_engine) as holder:
        holder.execute(
            select(Candidate).where(Candidate.id == cid).with_for_update()
        ).scalar_one()
        app = Application(
            candidate_id=cid,
            position_id=pos_id,
            source="manual",
            stage="new",
            scoring_status="running",
        )
        holder.add(app)
        holder.flush()
        app_id = app.id
        thread = threading.Thread(target=do_delete)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            with migrated_engine.connect().execution_options(
                isolation_level="AUTOCOMMIT"
            ) as probe:
                while True:
                    waiting = probe.execute(
                        text(
                            "SELECT 1 FROM pg_stat_activity "
                            "WHERE wait_event_type = 'Lock' "
                            "AND datname = current_database()"
                        )
                    ).first()
                    if waiting:
                        saw_wait = True
                        break
                    assert time.monotonic() < deadline, (
                        "DELETE never blocked on the candidate row lock"
                    )
                    if not thread.is_alive():
                        break
                    time.sleep(0.02)
        finally:
            holder.commit()
            thread.join(timeout=15)

    assert saw_wait, "DELETE returned without waiting for the candidate row lock"
    assert "exc" not in response, response.get("exc")
    assert response["r"].status_code == 409
    assert response["r"].json()["detail"] == "Cannot delete while scoring is running"
    assert client.get(f"/api/candidates/{cid}", headers=auth).status_code == 200
    with Session(migrated_engine) as s:
        assert s.get(Candidate, cid) is not None
        assert s.get(Application, app_id) is not None


def test_storage_failure_does_not_restore_a_committed_candidate_delete(
    client_with_storage_override, auth, migrated_engine
):
    """The CV blob is removed only after commit. A storage error then leaves the candidate gone
    and the blob still stored. Deleting the blob first would roll the candidate back."""
    tc, fake_s3 = client_with_storage_override
    content = unique_pdf()
    created = tc.post(
        "/api/candidates",
        headers=auth,
        files={"cv": ("cv.pdf", content, "application/octet-stream")},
    )
    assert created.status_code == 201
    cid = created.json()["id"]
    with Session(migrated_engine) as s:
        blob_key = s.get(Candidate, cid).cv_blob_key
    assert ("testbucket", blob_key) in fake_s3.objects

    def delete_object(Bucket, Key):
        raise ClientError(
            {"Error": {"Code": "InternalError", "Message": "storage down"}},
            "DeleteObject",
        )

    fake_s3.delete_object = delete_object

    with pytest.raises(ClientError):
        tc.delete(f"/api/candidates/{cid}", headers=auth)

    assert tc.get(f"/api/candidates/{cid}", headers=auth).status_code == 404
    assert ("testbucket", blob_key) in fake_s3.objects
    assert blob_key not in fake_s3.deleted
