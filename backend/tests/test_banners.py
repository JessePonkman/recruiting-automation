"""
Tests for Steps 6-8: POST /api/positions/{id}/banner endpoint.

This file imports app.routers.banners at the top level.  If that module does
not exist yet the entire file fails to collect — which is the expected RED
phase failure.  Each test name below maps to the failing behaviour.
"""

import io
import uuid

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from app.auth import create_access_token
from app.db import get_db
from app.llm import LLMError
from app.main import create_app
from app.models import User

# This import fails (and all tests in this file fail) until the router is implemented.
from app.routers.banners import get_image_generator
from app.routers.candidates import MAX_CV_BYTES

SECRET = "test-secret-banner"  # secret-scan: ignore

# ---------------------------------------------------------------------------
# Minimal image byte fixtures
# ---------------------------------------------------------------------------

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _make_png(w: int = 1, h: int = 1) -> bytes:
    img = Image.new("RGB", (w, h), (0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_jpeg(w: int = 1, h: int = 1) -> bytes:
    img = Image.new("RGB", (w, h), (255, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


FAKE_PNG_RESPONSE = _make_png(4, 6)  # the bytes our fake generator returns

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def jwt_secret(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)


def _create_client(migrated_engine, generator_fn):
    """Return a TestClient with the DB and image generator both overridden."""

    def _get_db():
        with Session(migrated_engine) as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_image_generator] = lambda: generator_fn
    return TestClient(app)


@pytest.fixture
def gen_calls(migrated_engine):
    """Client with a recording fake generator; yields (client, calls list)."""
    calls = []

    def fake_generator(prompt, images, model=None):
        calls.append({"prompt": prompt, "images": list(images)})
        return FAKE_PNG_RESPONSE

    client = _create_client(migrated_engine, fake_generator)
    yield client, calls


@pytest.fixture
def client(migrated_engine):
    """Client with the default fake generator (just returns FAKE_PNG_RESPONSE)."""
    client, _ = _client_and_calls(migrated_engine)
    yield client


def _client_and_calls(migrated_engine):
    calls = []

    def fake_generator(prompt, images, model=None):
        calls.append({"prompt": prompt, "images": list(images)})
        return FAKE_PNG_RESPONSE

    c = _create_client(migrated_engine, fake_generator)
    return c, calls


@pytest.fixture
def auth(migrated_engine):
    with Session(migrated_engine) as session:
        user = User(
            email=f"hr-{uuid.uuid4().hex[:10]}@example.com", password_hash="unused"
        )
        session.add(user)
        session.commit()
        return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def _create_position(client, auth, jd_text="Original JD wording"):
    r = client.post(
        "/api/positions",
        json={"title": "Staff Engineer", "jd_text": jd_text},
        headers=auth,
    )
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Step 6: basic HTTP contract
# ---------------------------------------------------------------------------


def test_banner_endpoint_requires_auth(migrated_engine):
    c, _ = _client_and_calls(migrated_engine)
    r = c.post("/api/positions/1/banner", data={"jd_text": "hello"})
    assert r.status_code == 401


def test_banner_endpoint_unknown_position_is_404(migrated_engine, auth):
    c, _ = _client_and_calls(migrated_engine)
    r = c.post(
        "/api/positions/2147483647/banner",
        data={"jd_text": "hello"},
        headers=auth,
    )
    assert r.status_code == 404


def test_banner_endpoint_returns_png_bytes_from_generator(migrated_engine, auth):
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "Edited JD"},
        headers=auth,
    )

    assert r.status_code == 200
    assert r.content == FAKE_PNG_RESPONSE


def test_banner_endpoint_content_type_is_image_png(migrated_engine, auth):
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "Edited JD"},
        headers=auth,
    )

    assert r.headers["content-type"] == "image/png"


def test_banner_endpoint_content_disposition_names_file(migrated_engine, auth):
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)
    pid = position["id"]

    r = c.post(
        f"/api/positions/{pid}/banner",
        data={"jd_text": "Edited JD"},
        headers=auth,
    )

    assert (
        r.headers["content-disposition"]
        == f'attachment; filename="banner-position-{pid}.png"'
    )


# ---------------------------------------------------------------------------
# Step 7: prompt building
# ---------------------------------------------------------------------------


def test_banner_prompt_contains_submitted_jd_text_not_stored(migrated_engine, auth):
    c, calls = _client_and_calls(migrated_engine)
    position = _create_position(c, auth, jd_text="Original stored JD")

    c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "Edited JD wording", "style": "navy", "notes": "say: hiring"},
        headers=auth,
    )

    prompt = calls[0]["prompt"]
    assert "Edited JD wording" in prompt
    assert "navy" in prompt
    assert "say: hiring" in prompt


def test_banner_prompt_contains_portrait_a4_instruction(migrated_engine, auth):
    c, calls = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)

    c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        headers=auth,
    )

    prompt = calls[0]["prompt"]
    assert "A4" in prompt or "210" in prompt or "portrait" in prompt.lower()


def test_banner_reference_files_are_labeled_style_reference_and_do_not_copy(
    migrated_engine, auth
):
    c, calls = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)
    png_bytes = _make_png()

    c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        files=[("references", ("ref.png", png_bytes, "image/png"))],
        headers=auth,
    )

    images = calls[0]["images"]
    assert len(images) == 1
    label, data, mime = images[0]
    # Label must mark it as style-reference only
    assert "style" in label.lower() or "reference" in label.lower()
    # Bytes must pass through unchanged
    assert data == png_bytes
    assert mime == "image/png"
    # Prompt must tell the model NOT to copy text/facts
    prompt = calls[0]["prompt"]
    assert "copy" in prompt.lower() or "text" in prompt.lower()


def test_banner_must_include_files_are_labeled_must_appear(migrated_engine, auth):
    c, calls = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)
    png_bytes = _make_png()

    c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        files=[("images", ("logo.png", png_bytes, "image/png"))],
        headers=auth,
    )

    images = calls[0]["images"]
    assert len(images) == 1
    label, data, _mime = images[0]
    assert (
        "must" in label.lower()
        or "appear" in label.lower()
        or "include" in label.lower()
    )
    assert data == png_bytes


def test_banner_reference_and_must_include_files_keep_upload_order(
    migrated_engine, auth
):
    c, calls = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)
    png_a = _make_png(1, 1)
    png_b = _make_png(2, 2)
    png_c = _make_png(3, 3)

    c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        files=[
            ("references", ("ref1.png", png_a, "image/png")),
            ("references", ("ref2.png", png_b, "image/png")),
            ("images", ("logo.png", png_c, "image/png")),
        ],
        headers=auth,
    )

    images = calls[0]["images"]
    # 2 references + 1 must-include = 3 total
    assert len(images) == 3
    # bytes should appear in submission order
    data_order = [data for _, data, _ in images]
    assert data_order == [png_a, png_b, png_c]


def test_banner_does_not_persist_jd_text(migrated_engine, auth):
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth, jd_text="Original stored JD")

    c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "Completely different edited JD"},
        headers=auth,
    )

    fetched = c.get(f"/api/positions/{position['id']}", headers=auth).json()
    assert fetched["jd_text"] == "Original stored JD"


# ---------------------------------------------------------------------------
# Step 8: validation and error handling
# ---------------------------------------------------------------------------


def test_banner_blank_jd_text_is_422(migrated_engine, auth):
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "   "},
        headers=auth,
    )

    assert r.status_code == 422


def test_banner_non_image_file_in_references_is_422(migrated_engine, auth):
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)
    pdf_bytes = b"%PDF-1.4 fake pdf content"

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        files=[("references", ("doc.pdf", pdf_bytes, "application/pdf"))],
        headers=auth,
    )

    assert r.status_code == 422


def test_banner_non_image_file_in_images_is_422(migrated_engine, auth):
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)
    pdf_bytes = b"%PDF-1.4 fake pdf content"

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        files=[("images", ("doc.pdf", pdf_bytes, "application/pdf"))],
        headers=auth,
    )

    assert r.status_code == 422


def test_banner_oversized_file_is_422(migrated_engine, auth):
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)
    # PNG magic + enough bytes to exceed the cap
    oversized = _PNG_MAGIC + b"\x00" * (MAX_CV_BYTES + 1)

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        files=[("references", ("big.png", oversized, "image/png"))],
        headers=auth,
    )

    assert r.status_code == 422


def test_banner_llm_error_is_502(migrated_engine, auth):
    def failing_generator(prompt, images, model=None):
        raise LLMError("model failed")

    c = _create_client(migrated_engine, failing_generator)

    with Session(migrated_engine) as session:
        user = User(
            email=f"hr-{uuid.uuid4().hex[:10]}@example.com", password_hash="unused"
        )
        session.add(user)
        session.commit()
        auth_hdr = {"Authorization": f"Bearer {create_access_token(user.id)}"}

    position = _create_position(c, auth_hdr)

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        headers=auth_hdr,
    )

    assert r.status_code == 502
    assert isinstance(r.json().get("detail"), str)


def test_banner_llm_error_detail_is_string(migrated_engine, auth):
    def failing_generator(prompt, images, model=None):
        raise LLMError("some specific failure")

    c = _create_client(migrated_engine, failing_generator)

    with Session(migrated_engine) as session:
        user = User(
            email=f"hr-{uuid.uuid4().hex[:10]}@example.com", password_hash="unused"
        )
        session.add(user)
        session.commit()
        auth_hdr = {"Authorization": f"Bearer {create_access_token(user.id)}"}

    position = _create_position(c, auth_hdr)

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        headers=auth_hdr,
    )

    detail = r.json().get("detail")
    assert isinstance(detail, str) and detail


def test_banner_zero_files_is_accepted(migrated_engine, auth):
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD with no files"},
        headers=auth,
    )

    assert r.status_code == 200


def test_banner_four_images_is_accepted(migrated_engine, auth):
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)
    png = _make_png()
    files = [("references", (f"r{i}.png", png, "image/png")) for i in range(2)]
    files += [("images", (f"m{i}.png", png, "image/png")) for i in range(2)]

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        files=files,
        headers=auth,
    )

    assert r.status_code == 200


def test_banner_more_than_four_images_is_422(migrated_engine, auth):
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)
    png = _make_png()
    files = [("references", (f"r{i}.png", png, "image/png")) for i in range(3)]
    files += [("images", (f"m{i}.png", png, "image/png")) for i in range(2)]

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        files=files,
        headers=auth,
    )

    assert r.status_code == 422
    assert "4" in r.json()["detail"]


# ---------------------------------------------------------------------------
# Mutation-killing tests (surviving mutants in _sniff_mime and _read_upload)
# ---------------------------------------------------------------------------


def _make_webp(w: int = 1, h: int = 1) -> bytes:
    """Return minimal valid WebP bytes via Pillow."""
    img = Image.new("RGB", (w, h), (0, 128, 255))
    buf = io.BytesIO()
    img.save(buf, format="WEBP")
    return buf.getvalue()


def test_banner_accepts_webp_image(migrated_engine, auth):
    """A valid WebP file must be accepted (kills the `== -> !=` and `and -> or` mutants in _sniff_mime)."""
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)
    webp_bytes = _make_webp()
    # Confirm the bytes actually start with RIFF...WEBP so this test is meaningful
    assert webp_bytes[:4] == b"RIFF" and webp_bytes[8:12] == b"WEBP"

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        files=[("references", ("ref.webp", webp_bytes, "image/webp"))],
        headers=auth,
    )

    assert r.status_code == 200


def test_banner_rejects_riff_non_webp_image(migrated_engine, auth):
    """A RIFF container that is NOT WebP must be rejected (kills `and -> or` mutant in _sniff_mime)."""
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)
    # Craft a RIFF header that says AVI instead of WEBP
    riff_avi = b"RIFF\x00\x00\x00\x00AVI " + b"\x00" * 20

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        files=[("references", ("notwebp.avi", riff_avi, "application/octet-stream"))],
        headers=auth,
    )

    assert r.status_code == 422


def test_banner_exactly_max_size_file_is_accepted(migrated_engine, auth):
    """A file of exactly MAX_CV_BYTES must pass (kills `> -> >=` mutant in _read_upload)."""
    c, _ = _client_and_calls(migrated_engine)
    position = _create_position(c, auth)
    # Build a PNG with a data chunk large enough to reach exactly MAX_CV_BYTES.
    # Simple approach: PNG magic + padding to hit the exact limit.
    # We need a *valid* PNG or at least RIFF-like header so sniff_mime returns non-None.
    # We'll use PNG magic and pad to exact length.
    padding = b"\x00" * (MAX_CV_BYTES - len(_PNG_MAGIC))
    exact_size = _PNG_MAGIC + padding
    assert len(exact_size) == MAX_CV_BYTES

    r = c.post(
        f"/api/positions/{position['id']}/banner",
        data={"jd_text": "JD"},
        files=[("references", ("exact.png", exact_size, "image/png"))],
        headers=auth,
    )

    # Exact size is NOT over the limit — must not return 422 for oversized
    assert r.status_code != 422 or "size" not in r.json().get("detail", "").lower()
