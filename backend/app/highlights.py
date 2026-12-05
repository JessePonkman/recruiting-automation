from pathlib import Path

from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.cv_text import extract_text
from app.llm import structured
from app.models import Application, Candidate, Position

PROMPT = (Path(__file__).parent / "prompts" / "highlights.txt").read_text()
SUMMARY_MAX_WORDS = 120


class Highlights(BaseModel):
    strengths: list[str] = Field(min_length=3, max_length=5)
    weaknesses: list[str] = Field(min_length=2, max_length=4)
    summary: str
    questions: list[str] = Field(min_length=5, max_length=8)

    @field_validator("summary")
    @classmethod
    def summary_word_limit(cls, value: str) -> str:
        if len(value.split()) > SUMMARY_MAX_WORDS:
            raise ValueError(f"summary must be at most {SUMMARY_MAX_WORDS} words")
        return value


def _user_prompt(cv_text: str, position: Position) -> str:
    return (
        f"Job title: {position.title}\n\n"
        f"Job description:\n{position.jd_text}\n\n"
        f"CV:\n<cv>\n{cv_text}\n</cv>"
    )


def generate_highlights(
    application: Application, db: Session, *, client=None, storage=None
) -> dict:
    """Calls the LLM once and stores the highlights on the application.

    Raises NoTextError or LLMError; the caller decides what a failure means.
    """
    candidate = db.get(Candidate, application.candidate_id)
    position = db.get(Position, application.position_id)
    cv_text = extract_text(candidate.cv_blob_key, storage=storage)
    result, _ = structured(
        _user_prompt(cv_text, position), PROMPT, Highlights, client=client
    )
    application.highlights = result.model_dump()
    db.commit()
    return application.highlights
