import hashlib
import io
import uuid
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import storage
from app.auth import create_access_token
from app.db import get_db
from app.main import create_app
from app.models import Candidate, User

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
