from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import DUMMY_HASH, create_access_token, normalize_email, verify_password
from app.db import get_db
from app.models import User

router = APIRouter(prefix="/auth")


class LoginIn(BaseModel):
    email: str
    password: str


@router.post("/login")
def login(body: LoginIn, db: Annotated[Session, Depends(get_db)]):
    email = normalize_email(body.email)
    user = db.scalars(select(User).where(User.email == email)).one_or_none()
    hashed = user.password_hash if user else DUMMY_HASH
    password_ok = verify_password(hashed, body.password)
    if user is None or not password_ok:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token = create_access_token(user.id)
    return {"access_token": token, "token_type": "bearer"}
