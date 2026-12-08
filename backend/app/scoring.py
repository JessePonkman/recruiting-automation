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
from app.triage import triage as _triage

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


def _fail(application: Application, db: Session, error: str) -> None:
    application.scoring_status = "failed"
    application.scoring_error = error
    db.commit()


def _finish_triage(
    application: Application,
    db: Session,
    to_stage: str,
    reason_prefix: str,
    verdict_key: str,
    filters: list[dict],
) -> None:
    """Write a system StageEvent new→to_stage and commit."""
    reqs = [f["requirement"] for f in filters if f["verdict"] == verdict_key]
    db.add(
        StageEvent(
            application_id=application.id,
            from_stage="new",
            to_stage=to_stage,
            reason=reason_prefix + ", ".join(reqs),
        )
    )
    application.stage = to_stage
    application.scoring_status = "done"
    db.commit()


def _handle_triage_outcome(
    application: Application, triage_result: dict, db: Session
) -> bool:
    """Re-read row, save triage dict, act on outcome. Returns True to continue scoring."""
    db.refresh(application, with_for_update=True)
    application.triage = triage_result
    outcome = triage_result["outcome"]

    if application.stage == "new":
        if outcome == "rejected":
            _finish_triage(
                application,
                db,
                "rejected",
                "triage: missing must-haves: ",
                "not_met",
                triage_result["filters"],
            )
            return False
        if outcome == "needs_review":
            _finish_triage(
                application,
                db,
                "needs_review",
                "triage: cannot tell from CV: ",
                "unknown",
                triage_result["filters"],
            )
            return False
    elif outcome != "passed":
        # HR moved the row while triage ran; non-pass → skip scoring
        application.scoring_status = "done"
        db.commit()
        return False

    # passed (stage new or HR-moved): commit triage dict, continue to scoring
    db.commit()
    return True


def _run_triage(
    application: Application,
    cv_text: str,
    position: Position,
    db: Session,
    client,
) -> bool:
    """Run the triage LLM call. Returns True if scoring should proceed."""
    try:
        triage_result = _triage(cv_text, position, client=client)
    except LLMError as exc:
        _fail(application, db, str(exc))
        return False
    return _handle_triage_outcome(application, triage_result, db)


def _apply_scores(
    application: Application,
    result: ScoreResult,
    model_version: str,
    position: Position,
    db: Session,
) -> None:
    """Persist scoring results and advance stage if still new."""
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
    if application.stage == "new":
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


def _try_highlights(application: Application, db: Session, client, storage) -> None:
    try:
        generate_highlights(application, db, client=client, storage=storage)
    except Exception:
        db.rollback()
        logging.getLogger(__name__).exception(
            "highlights failed for application %s", application.id
        )


def _run_scoring(
    application: Application,
    cv_text: str,
    position: Position,
    db: Session,
    client,
    storage,
) -> None:
    """Run the scoring LLM call, save results, then try highlights."""
    try:
        result, model_version = structured(
            _user_prompt(cv_text, position), RUBRIC, ScoreResult, client=client
        )
    except LLMError as exc:
        _fail(application, db, str(exc))
        return

    # re-read under a row lock (held until commit, not during the LLM call)
    db.refresh(application, with_for_update=True)
    _apply_scores(application, result, model_version, position, db)

    if application.passed:
        _try_highlights(application, db, client, storage)


def score_application(application_id: int, db: Session, *, client=None, storage=None):
    application = db.get(Application, application_id)
    if application is None:
        raise LookupError(f"application {application_id} not found")
    candidate = db.get(Candidate, application.candidate_id)
    position = db.get(Position, application.position_id)

    try:
        cv_text = extract_text(candidate.cv_blob_key, storage=storage)
    except NoTextError as exc:
        _fail(application, db, str(exc))
        return

    if application.triage is None and not _run_triage(
        application, cv_text, position, db, client
    ):
        return

    _run_scoring(application, cv_text, position, db, client, storage)
