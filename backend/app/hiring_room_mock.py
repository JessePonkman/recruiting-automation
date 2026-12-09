"""In-process Hiring Room stand-in. Tests and local runs point the poller here.

Each byDay call mints new people and returns everyone already minted for that
day. Every postulant shares one CV file. The vacancy id is fixed for the
process so HIRING_ROOM_VACANCY_POSITIONS can name it.
"""

import os
import random
import secrets
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

_NAMES = ("Ada", "Grace", "Alan", "Katherine", "Lin", "Radia")
_SURNAMES = ("Lovelace", "Hopper", "Turing", "Johnson", "Torvalds", "Perlman")
_BATCH = 2
_FILE_ID = "cv.pdf"


def _default_cv() -> bytes:
    path = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "cv_sample.pdf"
    return path.read_bytes()


class LoginIn(BaseModel):
    client_id: str = ""
    client_secret: str = ""
    username: str = ""
    password: str = ""
    grand_type: str | None = None


def _authorized(request: Request, token: str) -> None:
    if token not in request.app.state.tokens:
        raise HTTPException(status_code=401, detail="unauthorized")


def _person(vacancy_id: str, index: int, day: str) -> dict:
    suffix = uuid.uuid4().hex[:8]
    person = {
        "id": uuid.uuid4().hex[:24],
        "nombre": random.choice(_NAMES),
        "apellido": f"{random.choice(_SURNAMES)} {suffix}",
        "email": f"hr-{suffix}@example.com",
        "telefonoCelular": f"54911{random.randint(10000000, 99999999)}",
        "vacanteId": vacancy_id,
        "vacanteNombre": "Vacante",
        "fechaPostulacion": day,
        "fuente": "Web",
    }
    if index % 2 == 0:
        person["redesSociales"] = {"linkedin": f"https://www.linkedin.com/in/{suffix}"}
    return person


def _lookup(request: Request, postulant_id: str) -> dict:
    for person in request.app.state.minted:
        if person["id"] == postulant_id:
            return person
    raise HTTPException(status_code=404, detail="postulant not found")


def login(body: LoginIn, request: Request):
    fields = (body.client_id, body.client_secret, body.username, body.password)
    if not all(field.strip() for field in fields):
        raise HTTPException(status_code=400, detail="credentials required")
    token = secrets.token_urlsafe(16)
    request.app.state.tokens.add(token)
    request.app.state.logins.append(
        {
            "client_id": body.client_id,
            "client_secret": body.client_secret,
            "username": body.username,
            "password": body.password,
            "grand_type": body.grand_type,
        }
    )
    return {
        "token": token,
        "expiresIn": 86400,
        "tokenType": "Bearer",
        "refreshToken": secrets.token_urlsafe(16),
    }


def by_day(day: str, request: Request, token: str = ""):
    # ponytail: the whole day is one page; add page/pageSize when a day outgrows one response
    _authorized(request, token)
    start = len(request.app.state.minted)
    batch = [
        _person(request.app.state.vacancy_id, start + offset, day)
        for offset in range(_BATCH)
    ]
    people = request.app.state.by_day.setdefault(day, [])
    people.extend(batch)
    request.app.state.minted.extend(batch)
    request.app.state.pages.append(list(people))
    return {"total": len(people), "totalPaginas": 1, "curriculums": people}


def profile(postulant_id: str, request: Request, token: str = ""):
    _authorized(request, token)
    return _lookup(request, postulant_id)


def files(postulant_id: str, request: Request, token: str = ""):
    _authorized(request, token)
    _lookup(request, postulant_id)
    return {
        "result": "success",
        "archivos": [{"idFile": _FILE_ID, "description": "CV"}],
    }


def download(postulant_id: str, file_id: str, request: Request, token: str = ""):
    _authorized(request, token)
    _lookup(request, postulant_id)
    if file_id != _FILE_ID:
        raise HTTPException(status_code=404, detail="file not found")
    return Response(content=request.app.state.cv, media_type="application/pdf")


def create_app(vacancy_id: str = "vac-1", cv: bytes | None = None) -> FastAPI:
    app = FastAPI()
    app.state.vacancy_id = vacancy_id
    app.state.cv = _default_cv() if cv is None else cv
    app.state.by_day = {}
    app.state.minted = []
    app.state.pages = []
    app.state.tokens = set()
    app.state.logins = []
    app.add_api_route("/authenticate/login/users", login, methods=["POST"])
    app.add_api_route("/v0/postulants/byDay/", by_day, methods=["GET"])
    app.add_api_route("/v0/postulants/{postulant_id}", profile, methods=["GET"])
    app.add_api_route("/v0/postulants/{postulant_id}/files", files, methods=["GET"])
    app.add_api_route(
        "/v0/postulants/{postulant_id}/file/{file_id}", download, methods=["GET"]
    )
    return app


if __name__ == "__main__":
    import uvicorn

    vacancy = os.environ.get("HIRING_ROOM_MOCK_VACANCY_ID", "vac-1")
    # access log would record the token query parameter
    uvicorn.run(
        create_app(vacancy_id=vacancy),
        host="127.0.0.1",
        port=8099,
        access_log=False,
    )
