import io

import docx
from pypdf import PdfReader

from app.config import Settings
from app.storage import BlobStorage


class NoTextError(Exception):
    """The CV has no extractable text (e.g. a scanned PDF)."""


def extract_text(blob_key: str, storage=None) -> str:
    storage = storage or BlobStorage(Settings())
    data = storage.get(blob_key)
    if data.startswith(b"%PDF"):
        text = _pdf_text(data)
    elif data.startswith(b"PK\x03\x04"):
        text = _docx_text(data)
    else:
        raise ValueError(f"unsupported CV format: {blob_key}")
    text = text.strip()
    if not text:
        raise NoTextError(blob_key)
    return text


def _pdf_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _docx_text(data: bytes) -> str:
    # ponytail: body paragraphs only, table cells are skipped; add when CVs use table layouts
    document = docx.Document(io.BytesIO(data))
    return "\n".join(p.text for p in document.paragraphs)
