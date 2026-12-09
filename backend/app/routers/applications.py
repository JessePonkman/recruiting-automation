from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, StringConstraints, model_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import get_current_user, protected
from app.cv_text import NoTextError
from app.db import get_db, session_maker
from app.highlights import generate_highlights
from app.llm import LLMError
from app.models import (
    APPLICATION_SOURCES,
    STAGES,
    Application,
    Candidate,
    Position,
    StageEvent,
    User,
)

router = protected


def get_scoring_job() -> Callable[[], None]:
    """FastAPI dependency: returns a zero-arg callable that drains pending applications."""
    from app.worker import drain  # local import avoids any startup-time circular issue

    def _run() -> None:
        drain(session_maker())

    return _run


Text = Annotated[str, StringConstraints(strip_whitespace=True)]
# Forward moves along the pipeline. new -> scored and below_threshold are made by the scoring worker, not here.
FORWARD = {
    "scored": "shortlisted",
    "shortlisted": "interview",
    "interview": "offer",
    "offer": "hired",
}


class ApplicationIn(BaseModel):
    candidate_id: int
    position_id: int
    source: Literal[APPLICATION_SOURCES]
    referrer: Text | None = None

    @model_validator(mode="after")
    def referrer_iff_referral(self):
        if (self.source == "referral") != bool(self.referrer):
            raise ValueError("referrer is required if and only if source is referral")
        return self


class StageIn(BaseModel):
    to_stage: Literal[STAGES]
    reason: Text | None = None


def _allowed(current: str, to_stage: str, reason: str | None) -> bool:
    if to_stage == "rejected":
        return current != "rejected"
    if current == "needs_review" and to_stage == "new":
        return bool(reason)
    if current == "needs_review":
        return False
    if current == "below_threshold" and to_stage == "shortlisted":
        return bool(reason)
    return FORWARD.get(current) == to_stage


VIEW_FIELDS = (
    "id",
    "candidate_id",
    "position_id",
    "source",
    "referrer",
    "stage",
    "scoring_status",
)

DETAIL_FIELDS = (
    "scoring_error",
    "score_hard",
    "score_soft",
    "score_cultural",
    "score_rationale",
    "weighted_score",
    "passed",
    "highlights",
    "triage",
)


def _view(application: Application) -> dict:
    return {field: getattr(application, field) for field in VIEW_FIELDS}


@router.post("/applications", status_code=201)
def create_application(
    body: ApplicationIn,
    background_tasks: BackgroundTasks,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
    job: Annotated[Callable[[], None], Depends(get_scoring_job)],
):
    candidate = db.get(Candidate, body.candidate_id)
    position = db.get(Position, body.position_id)
    if candidate is None or position is None:
        raise HTTPException(status_code=404, detail="Candidate or position not found")
    if position.status == "closed":
        raise HTTPException(status_code=422, detail="Position is closed")
    referrer = body.referrer or None
    application = Application(
        candidate_id=body.candidate_id,
        position_id=body.position_id,
        source=body.source,
        referrer=referrer,
        stage="new",
        scoring_status="pending",
    )
    try:
        db.add(application)
        db.flush()
        db.add(
            StageEvent(
                application_id=application.id, to_stage="new", by_user_id=user.id
            )
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Application already exists for this candidate and position",
        ) from None
    background_tasks.add_task(job)
    return _view(application)


@router.get("/applications")
def list_applications(
    db: Annotated[Session, Depends(get_db)],
    position_id: int | None = None,
    stage: Literal[STAGES] | None = None,
):
    query = select(Application).order_by(Application.id)
    if position_id is not None:
        query = query.where(Application.position_id == position_id)
    if stage is not None:
        query = query.where(Application.stage == stage)
    return [_view(a) for a in db.scalars(query).all()]


@router.get("/applications/{application_id}")
def get_application(application_id: int, db: Annotated[Session, Depends(get_db)]):
    application = db.get(Application, application_id)
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found")
    rows = db.execute(
        select(StageEvent, User)
        .outerjoin(User, StageEvent.by_user_id == User.id)
        .where(StageEvent.application_id == application_id)
        .order_by(StageEvent.at, StageEvent.id)
    ).all()
    result = _view(application)
    result.update({field: getattr(application, field) for field in DETAIL_FIELDS})
    result["stage_events"] = [
        {
            "id": ev.id,
            "from_stage": ev.from_stage,
            "to_stage": ev.to_stage,
            "by_user": user.email if user is not None else None,
            "reason": ev.reason,
            "at": ev.at.isoformat(),
        }
        for ev, user in rows
    ]
    return result


@router.delete("/applications/{application_id}")
def delete_application(
    application_id: int,
    db: Annotated[Session, Depends(get_db)],
    _user: Annotated[User, Depends(get_current_user)],
):
    application = db.get(Application, application_id, with_for_update=True)
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found")
    if application.scoring_status == "running":
        raise HTTPException(
            status_code=409, detail="Cannot remove while scoring is running"
        )
    view = _view(application)
    db.execute(delete(StageEvent).where(StageEvent.application_id == application_id))
    db.delete(application)
    db.commit()
    return view


@router.post("/applications/{application_id}/rescore")
def rescore_application(
    application_id: int,
    db: Annotated[Session, Depends(get_db)],
):
    application = db.get(Application, application_id)
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found")
    # ponytail: ticket says failed or done; narrowed to stage new so the worker (which claims only new) always picks the row up
    if (
        application.scoring_status not in ("failed", "done")
        or application.stage != "new"
    ):
        raise HTTPException(
            status_code=409,
            detail=f"Cannot rescore while {application.scoring_status} at stage {application.stage}",
        )
    application.scoring_status = "pending"
    application.scoring_error = None
    db.commit()
    return _view(application)


@router.post("/applications/{application_id}/stage")
def move_stage(
    application_id: int,
    body: StageIn,
    background_tasks: BackgroundTasks,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
    job: Annotated[Callable[[], None], Depends(get_scoring_job)],
):
    application = db.get(Application, application_id, with_for_update=True)
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found")
    if not _allowed(application.stage, body.to_stage, body.reason):
        raise HTTPException(
            status_code=422,
            detail=f"Cannot move from {application.stage} to {body.to_stage}",
        )
    from_stage = application.stage
    reason = body.reason or None
    db.add(
        StageEvent(
            application_id=application.id,
            from_stage=from_stage,
            to_stage=body.to_stage,
            by_user_id=user.id,
            reason=reason,
        )
    )
    application.stage = body.to_stage
    if body.to_stage == "new":
        application.scoring_status = "pending"
        application.scoring_error = None
        db.commit()
        background_tasks.add_task(job)
    else:
        db.commit()
    return _view(application)


@router.post("/applications/{application_id}/highlights")
def create_highlights(
    application_id: int,
    db: Annotated[Session, Depends(get_db)],
):
    application = db.get(Application, application_id)
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found")
    try:
        return generate_highlights(application, db)
    except NoTextError:
        raise HTTPException(
            status_code=422, detail="CV has no extractable text"
        ) from None
    except LLMError:
        raise HTTPException(
            status_code=502, detail="Highlights could not be generated"
        ) from None
