"""Worker: turn Hiring Room postulants into candidates, then score new applications.

Run: python -m app.hiring_room [--once] [--every SECONDS]

Credentials and HIRING_ROOM_BASE_URL come from the environment. Point the base
URL at app.hiring_room_mock in tests; the real host is api.hiringroom.com.
"""

import argparse
import io
import json
import logging
import sys
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime

from fastapi import UploadFile
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.db import session_maker
from app.models import Application, Position, StageEvent
from app.routers.candidates import CvRejected, DuplicateCv, get_storage, store_cv
from app.worker import drain

log = logging.getLogger(__name__)

_REQUIRED = (
    "HIRING_ROOM_BASE_URL",
    "HIRING_ROOM_CLIENT_ID",
    "HIRING_ROOM_CLIENT_SECRET",
    "HIRING_ROOM_USERNAME",
    "HIRING_ROOM_PASSWORD",
)


def _positions(raw: str) -> dict[str, int]:
    mapping = {}
    for piece in raw.split(","):
        if not piece.strip():
            continue
        vacancy, position = piece.split(":", 1)
        mapping[vacancy.strip()] = int(position.strip())
    return mapping


def _settings() -> Settings:
    settings = Settings()
    blank = [name for name in _REQUIRED if not getattr(settings, name).strip()]
    if blank:
        raise ValueError(
            "hiring room poller needs " + ", ".join(blank) + " set in the environment"
        )
    _positions(settings.HIRING_ROOM_VACANCY_POSITIONS)
    return settings


def _url(base: str, path: str, **query: str) -> str:
    root = base.rstrip("/") + path
    if not query:
        return root
    return root + "?" + urllib.parse.urlencode(query)


def _read(url: str, payload: dict | None = None) -> bytes:
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(
        url, data=data, method="GET" if data is None else "POST"
    )
    if data is not None:
        request.add_header("content-type", "application/json")
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.read()


def _json(url: str, payload: dict | None = None) -> dict:
    return json.loads(_read(url, payload))


def _token(settings: Settings) -> str:
    body = _json(
        _url(settings.HIRING_ROOM_BASE_URL, "/authenticate/login/users"),
        {
            "grand_type": "password",
            "client_id": settings.HIRING_ROOM_CLIENT_ID,
            "client_secret": settings.HIRING_ROOM_CLIENT_SECRET,
            "username": settings.HIRING_ROOM_USERNAME,
            "password": settings.HIRING_ROOM_PASSWORD,
        },
    )
    return body["token"]


def _apply(db, candidate, vacancy_id, mapping) -> bool:
    position_id = mapping.get(vacancy_id)
    if position_id is None:
        log.info(
            "vacancy %s is not mapped; candidate %s stored without an application",
            vacancy_id,
            candidate.id,
        )
        return False
    position = db.get(Position, position_id)
    if position is None or position.status != "open":
        log.info(
            "vacancy %s position %s is closed; candidate %s stored without an application",
            vacancy_id,
            position_id,
            candidate.id,
        )
        return False
    application = Application(
        candidate_id=candidate.id,
        position_id=position.id,
        source="job_posting",
        stage="new",
        scoring_status="pending",
    )
    db.add(application)
    db.flush()
    db.add(StageEvent(application_id=application.id, to_stage="new"))
    db.commit()
    return True


def _ingest(db, storage, base: str, token: str, postulant_id: str, mapping) -> bool:
    profile = _json(_url(base, f"/v0/postulants/{postulant_id}", token=token))
    files = _json(_url(base, f"/v0/postulants/{postulant_id}/files", token=token))
    file_id = files["archivos"][0]["idFile"]
    cv = _read(_url(base, f"/v0/postulants/{postulant_id}/file/{file_id}", token=token))
    social = profile.get("redesSociales") or {}
    upload = UploadFile(file=io.BytesIO(cv), filename=file_id)
    try:
        candidate = store_cv(
            db,
            storage,
            upload,
            f"{profile.get('nombre', '')} {profile.get('apellido', '')}".strip(),
            profile.get("email") or "",
            profile.get("telefonoCelular") or "",
            social.get("linkedin") or "",
        )
    except DuplicateCv as err:
        log.info(
            "postulant %s is a duplicate of candidate %s",
            postulant_id,
            err.candidate_id,
        )
        return False
    except CvRejected as err:
        log.info("postulant %s skipped (%s)", postulant_id, err.reason)
        return False
    return _apply(db, candidate, profile.get("vacanteId"), mapping)


def poll(db, storage, settings: Settings) -> int:
    """Store today's postulants. Returns how many applications were opened."""
    mapping = _positions(settings.HIRING_ROOM_VACANCY_POSITIONS)
    token = _token(settings)
    day = datetime.now(UTC).strftime("%d-%m-%Y")
    page = _json(
        _url(
            settings.HIRING_ROOM_BASE_URL, "/v0/postulants/byDay/", day=day, token=token
        )
    )
    opened = 0
    for item in page["curriculums"]:
        if _ingest(
            db, storage, settings.HIRING_ROOM_BASE_URL, token, item["id"], mapping
        ):
            opened += 1
    return opened


def _once(factory, storage, settings: Settings, client) -> int:
    try:
        with factory() as db:
            opened = poll(db, storage, settings)
        if opened:
            drain(factory, client=client, storage=storage)
    except (OSError, json.JSONDecodeError, KeyError, IntegrityError) as exc:
        # type name only: str(exc) for urllib includes the URL, and the URL carries the token
        log.error("poll failed, will retry (%s)", type(exc).__name__)
        return 1
    return 0


def main(
    argv=None, *, session_factory=None, storage=None, client=None, sleep=time.sleep
) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.hiring_room",
        description="Ingest Hiring Room postulants and score new applications.",
    )
    parser.add_argument("--once", action="store_true", help="poll once and exit")
    parser.add_argument(
        "--every", type=float, default=60, help="seconds between polls (default 60)"
    )
    args = parser.parse_args(argv)
    try:
        settings = _settings()
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    factory = session_factory or session_maker()
    blobs = storage or get_storage()
    while True:
        code = _once(factory, blobs, settings, client)
        if args.once:
            return code
        sleep(args.every)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())
