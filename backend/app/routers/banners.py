"""POST /api/positions/{id}/banner — generate a PNG banner for a position."""

from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from fastapi import Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app import llm
from app.auth import protected
from app.db import get_db
from app.llm import LLMError
from app.models import Position
from app.routers.candidates import MAX_CV_BYTES

router = protected

_PROMPT_TEMPLATE = (Path(__file__).parent.parent / "prompts" / "banner.txt").read_text()


def get_image_generator():
    """FastAPI dependency; override in tests via app.dependency_overrides."""
    return llm.generate_image


def _sniff_mime(data: bytes) -> str | None:
    """Return MIME type for PNG, JPEG, or WebP by magic bytes; None if unrecognised."""
    if data[:4] == b"\x89PNG":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _read_upload(upload: UploadFile) -> tuple[bytes, str]:
    """Read upload (up to cap+1 bytes), validate size and image type. Returns (data, sniffed_mime)."""
    data = upload.file.read(MAX_CV_BYTES + 1)
    if len(data) > MAX_CV_BYTES:
        raise HTTPException(
            status_code=422, detail="File exceeds the maximum allowed size"
        )
    mime = _sniff_mime(data)
    if mime is None:
        raise HTTPException(
            status_code=422, detail="Only PNG, JPEG, and WebP images are accepted"
        )
    return data, mime


@router.post("/positions/{position_id}/banner")
def generate_banner(
    position_id: int,
    jd_text: Annotated[str, Form()],
    style: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
    references: Annotated[list[UploadFile], File()] = [],  # noqa: B006
    images: Annotated[list[UploadFile], File()] = [],  # noqa: B006
    db: Annotated[Session, Depends(get_db)] = None,  # type: ignore[assignment]
    generator: Annotated[
        Callable[[str, list], bytes] | None, Depends(get_image_generator)
    ] = None,
) -> Response:
    """Generate a banner PNG for the given position."""
    if not jd_text.strip():
        raise HTTPException(status_code=422, detail="jd_text must not be blank")

    position = db.get(Position, position_id)  # type: ignore[union-attr]
    if position is None:
        raise HTTPException(status_code=404, detail="Position not found")
    if len(references) + len(images) > 4:  # flux-2-klein accepts input_image_0..3
        raise HTTPException(status_code=422, detail="At most 4 images")

    image_list: list[tuple[str, bytes, str]] = []
    for upload in references:
        data, mime = _read_upload(upload)
        image_list.append(("style reference", data, mime))
    for upload in images:
        data, mime = _read_upload(upload)
        image_list.append(("must appear", data, mime))

    prompt = _PROMPT_TEMPLATE.format(jd_text=jd_text, style=style, notes=notes)

    try:
        png_bytes = generator(prompt, image_list)
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "Content-Disposition": f'attachment; filename="banner-position-{position_id}.png"'
        },
    )
