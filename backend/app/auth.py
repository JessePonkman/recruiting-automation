import time
from typing import Annotated

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_db
from app.models import User

ALGORITHM = "HS256"
_hasher = PasswordHasher()
# Checked against when the email is unknown, so unknown and wrong-password logins take the same time.
DUMMY_HASH = _hasher.hash("unused-placeholder")


def normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _secret(settings: Settings) -> str:
    # Fail closed: an empty secret must never sign or accept a token.
    if not settings.JWT_SECRET:
        raise RuntimeError("JWT_SECRET is not set; refusing to issue or verify tokens")
    return settings.JWT_SECRET


def create_access_token(user_id: int) -> str:
    settings = Settings()
    now = int(time.time())
    exp = now + settings.JWT_EXPIRE_MINUTES * 60
    claims = {"sub": str(user_id), "iat": now, "exp": exp}
    return jwt.encode(claims, _secret(settings), algorithm=ALGORITHM)


def get_current_user(
    db: Annotated[Session, Depends(get_db)],
    authorization: Annotated[str, Header()] = "",
) -> User:
    unauthorized = HTTPException(
        status_code=401,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer":
        raise unauthorized
    try:
        claims = jwt.decode(
            token,
            _secret(Settings()),
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
        user = db.get(User, int(claims["sub"]))
    except (jwt.PyJWTError, ValueError):
        raise unauthorized from None
    if user is None:
        raise unauthorized
    return user


# Every router attached to this prefix requires a valid token. Later routers import it.
protected = APIRouter(prefix="/api", dependencies=[Depends(get_current_user)])
