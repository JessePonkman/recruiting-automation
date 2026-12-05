import logging
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.cv_text import NoTextError, extract_text
from app.highlights import generate_highlights
from app.llm import LLMError, structured
from app.models import Application, Candidate, Position, StageEvent
from app.threshold import evaluate

RUBRIC = (Path(__file__).parent / "prompts" / "score_rubric.txt").read_text()
NO_VALUES = {"score": None, "evidence": [], "gaps": [], "note": "no values profile"}

Score = Annotated[int, Field(strict=True, ge=0, le=100)]


class PlaneScore(BaseModel):
    score: Score
    evidence: list[str]
    gaps: list[str]


class ScoreResult(BaseModel):
    hard: PlaneScore
    soft: PlaneScore
    cultural: PlaneScore | None


def _user_prompt(cv_text: str, position: Position) -> str:
    return (
        f"Job title: {position.title}\n\n"
        f"Job description:\n{position.jd_text}\n\n"
        f"Company values profile:\n{position.values_profile}\n\n"
        f"CV:\n<cv>\n{cv_text}\n</cv>"
    )


def score_application(application_id: int, db: Session, *, client=None, storage=None):
    application = db.get(Application, application_id)
    if application is None:
        raise LookupError(f"application {application_id} not found")
    candidate = db.get(Candidate, application.candidate_id)
    position = db.get(Position, application.position_id)
    try:
        cv_text = extract_text(candidate.cv_blob_key, storage=storage)
        result, model_version = structured(
            _user_prompt(cv_text, position), RUBRIC, ScoreResult, client=client
        )
    except (NoTextError, LLMError) as exc:
        application.scoring_status = "failed"
        application.scoring_error = str(exc)
        db.commit()
        return

    # re-read the stage under a row lock (held until commit, not during the LLM call)
    db.refresh(application, with_for_update=True)
    cultural = result.cultural if position.values_profile.strip() else None
    application.score_hard = result.hard.score
    application.score_soft = result.soft.score
    application.score_cultural = cultural.score if cultural is not None else None
    application.score_rationale = {
        "hard": result.hard.model_dump(),
        "soft": result.soft.model_dump(),
        "cultural": cultural.model_dump() if cultural is not None else NO_VALUES,
    }
    application.model_version = model_version
    application.scoring_status = "done"
    application.scoring_error = None
    application.weighted_score, application.passed = evaluate(
        {
            "hard": application.score_hard,
            "soft": application.score_soft,
            "cultural": application.score_cultural,
        },
        position.scoring_config,
    )
    if application.stage == "new":  # HR may have moved it while the LLM ran
        db.add(
            StageEvent(
                application_id=application.id,
                from_stage="new",
                to_stage="scored",
            )
        )
        application.stage = "scored"
        if not application.passed:
            db.add(
                StageEvent(
                    application_id=application.id,
                    from_stage="scored",
                    to_stage="below_threshold",
                    reason="below threshold",
                )
            )
            application.stage = "below_threshold"
    db.commit()
    if application.passed:
        try:
            generate_highlights(application, db, client=client, storage=storage)
        except (
            Exception
        ):  # scoring is already saved; highlights can be requested on demand
            db.rollback()
            logging.getLogger(__name__).exception(
                "highlights failed for application %s", application.id
            )
