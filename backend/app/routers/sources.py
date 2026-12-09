"""Route: POST /api/sources/{source}/run

Triggers one ingest pass of the email_ingest or hiring_room worker.
Requires a bearer token (auth guard comes from the protected router).
Plain def (not async def) because the workers make blocking calls.
"""

from typing import Annotated

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session, sessionmaker

import app.email_ingest as _email_ingest
import app.hiring_room as _hiring_room
from app.auth import protected
from app.db import get_db
from app.routers.candidates import get_storage
from app.storage import BlobStorage

router = protected

_WORKERS = {
    "mail": _email_ingest.main,
    "hiring-room": _hiring_room.main,
}

_NOT_CONFIGURED = {
    "mail": "Mail is not configured on the server",
    "hiring-room": "Hiring Room is not configured on the server",
}

_POLL_FAILED = {
    "mail": "Mail poll failed; check the server log",
    "hiring-room": "Hiring Room poll failed; check the server log",
}


@router.post("/sources/{source}/run")
def run_source(
    source: str,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[BlobStorage, Depends(get_storage)],
):
    worker = _WORKERS.get(source)
    if worker is None:
        raise HTTPException(status_code=404, detail=f"Unknown source: {source}")

    factory = sessionmaker(bind=db.get_bind())
    exit_code = worker(["--once"], session_factory=factory, storage=storage)

    if exit_code == 2:
        raise HTTPException(status_code=503, detail=_NOT_CONFIGURED[source])
    if exit_code != 0:
        raise HTTPException(status_code=502, detail=_POLL_FAILED[source])

    return {"source": source, "status": "ok"}
