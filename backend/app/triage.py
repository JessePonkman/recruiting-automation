from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from app.llm import structured

PROMPT = (Path(__file__).parent / "prompts" / "triage.txt").read_text()


class FilterResult(BaseModel):
    requirement: str
    verdict: Literal["met", "not_met", "unknown"]
    evidence: list[str]


class TriageResult(BaseModel):
    filters: list[FilterResult]


def triage(cv_text: str, position, *, client=None) -> dict:
    """Check cv_text against position's must-have requirements.

    Returns {filters, outcome, model_version}.
    outcome is determined by Python, not the model:
      any not_met -> 'rejected'
      else any unknown -> 'needs_review'
      else 'passed' (including empty filters)
    """
    prompt = f"Job description:\n{position.jd_text}\n\nCV:\n<cv>\n{cv_text}\n</cv>"
    result, model_version = structured(prompt, PROMPT, TriageResult, client=client)
    filters = [f.model_dump() for f in result.filters]
    outcome = _outcome(filters)
    return {"filters": filters, "outcome": outcome, "model_version": model_version}


def _outcome(filters: list[dict]) -> str:
    if any(f["verdict"] == "not_met" for f in filters):
        return "rejected"
    if any(f["verdict"] == "unknown" for f in filters):
        return "needs_review"
    return "passed"
