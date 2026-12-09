import hashlib
import io
import zipfile
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated
from urllib.parse import urlsplit, urlunsplit

from fastapi import Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import normalize_email, protected
from app.config import Settings
from app.db import get_db
from app.models import Application, Candidate, StageEvent
from app.storage import BlobStorage

# The protected router carries the auth dependency and the /api prefix; this module's routes live under it.
router = protected

MAX_CV_BYTES = 10 * 1024 * 1024
MAX_BULK_FILES = 50
PRESIGNED_TTL_SECONDS = 300
CONTENT_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


@lru_cache
def get_storage() -> BlobStorage:
    return BlobStorage(Settings())


def detect_kind(data: bytes) -> str | None:
    """Type by content: PDF magic bytes, or a zip holding the parts every DOCX has."""
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = set(z.namelist())
        except zipfile.BadZipFile:
            return None
        if {"[Content_Types].xml", "word/document.xml"} <= names:
            return "docx"
    return None


def normalize_linkedin(url: str) -> str:
    parts = urlsplit(url.strip())
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))


def _find_duplicate(
    db: Session,
    sha256: str | None,
    email: str | None,
    linkedin_url: str | None,
    exclude_id: int | None = None,
) -> Candidate | None:
    matches = []
    if sha256:
        matches.append(Candidate.cv_sha256 == sha256)
    if email:
        matches.append(Candidate.email == email)
    if linkedin_url:
        matches.append(Candidate.linkedin_url == linkedin_url)
    if not matches:
        return None
    query = select(Candidate).where(or_(*matches))
    if exclude_id is not None:
        query = query.where(Candidate.id != exclude_id)
    return db.scalars(query.order_by(Candidate.id)).first()


def _candidate_json(c: Candidate) -> dict:
    return {
        "id": c.id,
        "full_name": c.full_name,
        "email": c.email,
        "phone": c.phone,
        "linkedin_url": c.linkedin_url,
        "cv_sha256": c.cv_sha256,
        "cv_uploaded_at": c.cv_uploaded_at,
    }


def _get_or_404(
    db: Session, candidate_id: int, *, for_update: bool = False
) -> Candidate:
    candidate = db.get(Candidate, candidate_id, with_for_update=for_update)
    if candidate is None:
        raise HTTPException(status_code=404, detail="Candidate not found")
    return candidate


class CvRejected(Exception):
    """A file that cannot become a candidate."""

    def __init__(self, status_code: int, reason: str):
        super().__init__(reason)
        self.status_code = status_code
        self.reason = reason


class DuplicateCv(Exception):
    """The file or its email/LinkedIn already belongs to this candidate."""

    def __init__(self, candidate_id: int):
        super().__init__(candidate_id)
        self.candidate_id = candidate_id


def store_cv(
    db: Session,
    storage: BlobStorage,
    cv: UploadFile,
    full_name: str = "",
    email: str = "",
    phone: str = "",
    linkedin_url: str = "",
) -> Candidate:
    data = cv.file.read(MAX_CV_BYTES + 1)
    if not data:
        raise CvRejected(422, "CV file is empty")
    if len(data) > MAX_CV_BYTES:
        raise CvRejected(413, "CV file exceeds 10 MB")
    kind = detect_kind(data)
    if kind is None:
        raise CvRejected(415, "CV must be a PDF or DOCX file")

    sha256 = hashlib.sha256(data).hexdigest()
    email_norm = normalize_email(email) or None
    linkedin_norm = normalize_linkedin(linkedin_url) or None
    existing = _find_duplicate(db, sha256, email_norm, linkedin_norm)
    if existing is not None:
        raise DuplicateCv(existing.id)

    key = f"cv/{sha256}.{kind}"
    storage.put(key, data, CONTENT_TYPES[kind])
    candidate = Candidate(
        full_name=full_name.strip(),
        email=email_norm,
        phone=phone.strip(),
        linkedin_url=linkedin_norm,
        cv_blob_key=key,
        cv_sha256=sha256,
        cv_kind="raw",
        cv_uploaded_at=datetime.now(UTC),
    )
    db.add(candidate)
    db.commit()
    return candidate


def _duplicate_409(candidate_id: int) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={"message": "Candidate already exists", "candidate_id": candidate_id},
    )


class CandidateIn(BaseModel):
    full_name: str = ""
    email: str = ""
    phone: str = ""
    linkedin_url: str = ""


@router.post("/candidates", status_code=201)
def create_candidate(
    cv: Annotated[UploadFile, File()],
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[BlobStorage, Depends(get_storage)],
    full_name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    phone: Annotated[str, Form()] = "",
    linkedin_url: Annotated[str, Form()] = "",
):
    try:
        candidate = store_cv(db, storage, cv, full_name, email, phone, linkedin_url)
    except CvRejected as e:
        raise HTTPException(status_code=e.status_code, detail=e.reason)
    except DuplicateCv as e:
        raise _duplicate_409(e.candidate_id)
    return _candidate_json(candidate)


@router.post("/candidates/bulk")
def bulk_create_candidates(
    cvs: Annotated[list[UploadFile], File(alias="cv")],
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[BlobStorage, Depends(get_storage)],
):
    if len(cvs) > MAX_BULK_FILES:
        raise HTTPException(
            status_code=413, detail=f"At most {MAX_BULK_FILES} files per batch"
        )
    results = []
    for cv in cvs:
        try:
            candidate = store_cv(db, storage, cv)
        except CvRejected as e:
            results.append(
                {"filename": cv.filename, "status": "error", "reason": e.reason}
            )
        except DuplicateCv as e:
            results.append(
                {
                    "filename": cv.filename,
                    "status": "duplicate",
                    "candidate_id": e.candidate_id,
                }
            )
        else:
            results.append(
                {
                    "filename": cv.filename,
                    "status": "created",
                    "candidate_id": candidate.id,
                }
            )
    return {"results": results}


@router.get("/candidates")
def list_candidates(
    db: Annotated[Session, Depends(get_db)],
    q: str = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    query = select(Candidate)
    count = select(func.count(Candidate.id))
    if q:
        pattern = f"%{q}%"
        match = or_(Candidate.full_name.ilike(pattern), Candidate.email.ilike(pattern))
        query = query.where(match)
        count = count.where(match)
    rows = db.scalars(query.order_by(Candidate.id).limit(limit).offset(offset)).all()
    return {
        "items": [_candidate_json(c) for c in rows],
        "total": db.scalar(count),
        "limit": limit,
        "offset": offset,
    }


@router.get("/candidates/{candidate_id}")
def get_candidate(candidate_id: int, db: Annotated[Session, Depends(get_db)]):
    return _candidate_json(_get_or_404(db, candidate_id))


@router.get("/candidates/{candidate_id}/cv")
def get_cv(
    candidate_id: int,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[BlobStorage, Depends(get_storage)],
):
    candidate = _get_or_404(db, candidate_id)
    url = storage.presigned_url(candidate.cv_blob_key, PRESIGNED_TTL_SECONDS)
    return RedirectResponse(url, status_code=307)


@router.put("/candidates/{candidate_id}")
def update_candidate(
    candidate_id: int, body: CandidateIn, db: Annotated[Session, Depends(get_db)]
):
    candidate = _get_or_404(db, candidate_id)
    email = normalize_email(body.email) or None
    linkedin = normalize_linkedin(body.linkedin_url) or None
    candidate.full_name = body.full_name.strip()
    candidate.email = email
    candidate.phone = body.phone.strip()
    candidate.linkedin_url = linkedin
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        other = _find_duplicate(db, None, email, linkedin, exclude_id=candidate_id)
        if other is None:
            raise
        raise _duplicate_409(other.id)
    return _candidate_json(candidate)


@router.delete("/candidates/{candidate_id}")
def delete_candidate(
    candidate_id: int,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[BlobStorage, Depends(get_storage)],
):
    candidate = _get_or_404(db, candidate_id, for_update=True)
    applications = db.scalars(
        select(Application)
        .where(Application.candidate_id == candidate_id)
        .with_for_update()
    ).all()
    if any(row.scoring_status == "running" for row in applications):
        raise HTTPException(
            status_code=409, detail="Cannot delete while scoring is running"
        )
    body = _candidate_json(candidate)
    key = candidate.cv_blob_key
    ids = [row.id for row in applications]
    if ids:
        db.execute(delete(StageEvent).where(StageEvent.application_id.in_(ids)))
        for row in applications:
            db.delete(row)
    db.delete(candidate)
    db.commit()
    storage.delete(key)
    return body
