"""Tests for app.triage (plan steps 2 and 3).

All imports from app.triage will raise ImportError in RED (the module does not exist yet).
ImportError for a module the plan says does not exist is explicitly acceptable.
"""

from types import SimpleNamespace

import pytest
from test_scoring import FakeClient

from app.triage import TriageResult, triage

# ---------------------------------------------------------------------------
# Scripted replies for the triage LLM call
# ---------------------------------------------------------------------------

_ALL_MET = {
    "filters": [
        {
            "requirement": "3+ years Python",
            "verdict": "met",
            "evidence": ["six years of Python experience"],
        }
    ]
}
_NOT_MET = {
    "filters": [
        {
            "requirement": "3+ years Python",
            "verdict": "not_met",
            "evidence": [],
        }
    ]
}
_UNKNOWN = {
    "filters": [
        {
            "requirement": "Advanced English",
            "verdict": "unknown",
            "evidence": [],
        }
    ]
}
_MULTI = {
    "filters": [
        {"requirement": "Python", "verdict": "not_met", "evidence": []},
        {"requirement": "English", "verdict": "unknown", "evidence": []},
    ]
}
_EMPTY = {"filters": []}


def _pos(jd="Requisitos excluyentes:\n- Python"):
    return SimpleNamespace(title="Backend Eng", jd_text=jd)


def _run_triage(
    scripted_reply, cv="cv content", jd="Requisitos excluyentes:\n- Python"
):
    client = FakeClient(scripted_reply)
    result = triage(cv, _pos(jd), client=client)
    return result, client


# ---------------------------------------------------------------------------
# Step 2: outcome decision rule
# ---------------------------------------------------------------------------


def test_all_met_gives_passed_outcome():
    result, _ = _run_triage(_ALL_MET)
    assert result["outcome"] == "passed"


def test_any_not_met_gives_rejected_outcome():
    result, _ = _run_triage(_NOT_MET)
    assert result["outcome"] == "rejected"


def test_unknown_with_no_not_met_gives_needs_review_outcome():
    result, _ = _run_triage(_UNKNOWN)
    assert result["outcome"] == "needs_review"


def test_empty_filters_gives_passed_outcome():
    result, _ = _run_triage(_EMPTY)
    assert result["outcome"] == "passed"


def test_not_met_takes_precedence_over_unknown():
    result, _ = _run_triage(_MULTI)
    assert result["outcome"] == "rejected"


def test_result_includes_filters_list_and_model_version():
    result, _ = _run_triage(_ALL_MET)
    assert "filters" in result
    assert "model_version" in result
    assert isinstance(result["filters"], list)
    assert len(result["filters"]) == 1
    assert result["filters"][0]["verdict"] == "met"


# ---------------------------------------------------------------------------
# Step 2: TriageResult schema
# ---------------------------------------------------------------------------


def test_triage_result_schema_accepts_valid_payload():
    r = TriageResult.model_validate({"filters": []})
    assert r.filters == []


def test_triage_result_schema_rejects_bad_verdict():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        TriageResult.model_validate(
            {"filters": [{"requirement": "Python", "verdict": "maybe", "evidence": []}]}
        )


def test_triage_result_schema_requires_evidence_list():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        TriageResult.model_validate(
            {
                "filters": [{"requirement": "Python", "verdict": "met"}]
            }  # evidence missing
        )


# ---------------------------------------------------------------------------
# Step 3: prompt – system message content
# ---------------------------------------------------------------------------


def test_system_message_names_spanish_and_english_headings():
    _run_triage(_EMPTY)
    # We only have one test call: build a fresh client so we can inspect messages.
    client = FakeClient(_EMPTY)
    triage("cv text", _pos(), client=client)
    system_msg = client.calls[0]["system"]
    assert "requisitos excluyentes" in system_msg.lower(), system_msg[:200]
    assert "must have" in system_msg.lower(), system_msg[:200]


def test_system_message_names_additional_headings():
    client = FakeClient(_EMPTY)
    triage("cv text", _pos(), client=client)
    system_msg = client.calls[0]["system"]
    # Plan step 3: 'requisitos obligatorios', 'imprescindible', 'indispensable', 'must-haves', 'required'
    assert any(
        h in system_msg.lower()
        for h in ("requisitos obligatorios", "imprescindible", "must-haves", "required")
    ), (
        f"Expected at least one additional heading in system message, got:\n{system_msg[:300]}"
    )


def test_system_message_names_the_unknown_rule():
    client = FakeClient(_EMPTY)
    triage("cv text", _pos(), client=client)
    system_msg = client.calls[0]["system"]
    assert "unknown" in system_msg.lower(), system_msg[:200]


def test_system_message_ignores_protected_attributes():
    """Same wording style as score_rubric.txt (plan step 3)."""
    client = FakeClient(_EMPTY)
    triage("cv text", _pos(), client=client)
    system_msg = client.calls[0]["system"]
    assert "ignore" in system_msg.lower(), system_msg[:200]


# ---------------------------------------------------------------------------
# Step 3: prompt – human message content
# ---------------------------------------------------------------------------


def test_human_message_carries_jd_text():
    jd = "Requisitos excluyentes:\n- 3 years Python."
    client = FakeClient(_EMPTY)
    triage("my cv content", _pos(jd), client=client)
    human_msg = client.calls[0]["human"]
    assert jd in human_msg, human_msg[:300]


def test_human_message_has_cv_in_fence():
    cv = "My CV: five years of Python and PostgreSQL."
    client = FakeClient(_EMPTY)
    triage(cv, _pos(), client=client)
    human_msg = client.calls[0]["human"]
    assert "<cv>" in human_msg, human_msg[:300]
    assert cv in human_msg, human_msg[:300]
    assert "</cv>" in human_msg, human_msg[:300]
    # CV is inside the fence
    inside = human_msg.split("<cv>")[1].split("</cv>")[0]
    assert cv in inside, f"CV not fenced in <cv></cv>: {human_msg[:300]}"
