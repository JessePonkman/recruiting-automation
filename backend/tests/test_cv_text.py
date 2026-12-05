import io
from pathlib import Path

import docx
import pytest

from app.cv_text import NoTextError, extract_text

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED = (
    "Sample Candidate\n"
    "Software engineer with six years of Python and PostgreSQL experience."
)


class FakeStorage:
    """In-memory stand-in for BlobStorage; only get() is used by extract_text."""

    def __init__(self, blobs):
        self.blobs = blobs

    def get(self, key):
        return self.blobs[key]


def fixture_storage(name):
    return FakeStorage({"cv/current": (FIXTURES / name).read_bytes()})


def test_pdf_cv_returns_its_text():
    text = extract_text("cv/current", storage=fixture_storage("cv_sample.pdf"))

    assert text == EXPECTED


def test_docx_cv_returns_its_text():
    text = extract_text("cv/current", storage=fixture_storage("cv_sample.docx"))

    assert text == EXPECTED


def test_scanned_pdf_without_text_raises_no_text_error():
    with pytest.raises(NoTextError):
        extract_text("cv/current", storage=fixture_storage("cv_scanned.pdf"))


def test_docx_with_only_blank_paragraphs_raises_no_text_error():
    doc = docx.Document()
    doc.add_paragraph("   ")
    buf = io.BytesIO()
    doc.save(buf)
    storage = FakeStorage({"cv/current": buf.getvalue()})

    with pytest.raises(NoTextError):
        extract_text("cv/current", storage=storage)


def test_unknown_format_is_rejected():
    storage = FakeStorage({"cv/current": b"plain text, not a CV file"})

    with pytest.raises(ValueError):
        extract_text("cv/current", storage=storage)
