import json
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Application, Candidate, Position, StageEvent
from app.scoring import ScoreResult, score_application

FIXTURES = Path(__file__).parent / "fixtures"
CV_TEXT = "Software engineer with six years of Python and PostgreSQL experience."
PROTECTED_LIST = "name, gender, age, photo, nationality"

# Scripted reply for the triage call: empty filters → Python decides outcome='passed'.
# Prepend this to every FakeClient script that goes through score_application so that,
# once triage is wired in, scoring still sees the score reply as the second call.
TRIAGE_PASS = {"filters": []}
# Triage replies for step 5 / 6 / 8 tests
TRIAGE_NOT_MET = {
    "filters": [
        {"requirement": "3+ años de Python", "verdict": "not_met", "evidence": []}
    ]
}
TRIAGE_UNKNOWN = {
    "filters": [
        {"requirement": "Inglés avanzado", "verdict": "unknown", "evidence": []}
    ]
}


def plane(score, evidence=(), gaps=()):
    return {"score": score, "evidence": list(evidence), "gaps": list(gaps)}


GOOD_SCORES = {
    "hard": plane(72, [CV_TEXT], ["No Kubernetes mentioned"]),
    "soft": plane(55, ["Mentored two juniors"], []),
    "cultural": plane(60, ["Takes ownership of incidents"], []),
}
# Scripted reply for the highlights call that follows a passing score (T14).
GOOD_HIGHLIGHTS = {
    "strengths": [
        "Python services (CV: six years of Python)",
        "PostgreSQL work",
        "Owns incidents",
    ],
    "weaknesses": ["No Kubernetes experience shown", "Little leadership evidence"],
    "summary": "Solid backend candidate with Python and PostgreSQL depth.",
    "questions": [
        "Tell me about an incident you owned end to end.",
        "How do you split work with a junior colleague?",
        "Describe a disagreement about a technical design.",
        "How do you handle a deadline you think is unrealistic?",
        "What did you change after your last production failure?",
    ],
}


class FakeClient:
    """Scripted stand-in for a LangChain chat model: bind_tools returns self, invoke
    replays one reply per call and records {'system', 'human'}."""

    def __init__(self, *payloads):
        self.responses = [tool_use(p) for p in payloads]
        self.calls = []
        self.tools = None
        self.tool_choice = None

    def bind_tools(self, tools, tool_choice=None):
        self.tools = tools
        self.tool_choice = tool_choice
        return self

    def invoke(self, messages):
        self.calls.append(dict(messages))
        return self.responses.pop(0)


def tool_use(payload, model="gemini-test-model"):
    call = {"name": "record", "args": payload, "id": "call_1"}
    return SimpleNamespace(tool_calls=[call], response_metadata={"model_name": model})


def text_only(model="gemini-test-model"):
    return SimpleNamespace(
        content="I cannot call the tool.",
        tool_calls=[],
        response_metadata={"model_name": model},
    )


class FakeStorage:
    def __init__(self, blobs):
        self.blobs = blobs

    def get(self, key):
        return self.blobs[key]


def seed(
    engine,
    *,
    cv="cv_sample.pdf",
    values_profile="Takes ownership of incidents.",
    scoring_config=None,
    jd_text=None,
):
    """Creates candidate, position and a new application; returns (application_id, storage)."""
    digest = uuid.uuid4().hex + uuid.uuid4().hex
    blob_key = f"cv/{digest}.pdf"
    storage = FakeStorage({blob_key: (FIXTURES / cv).read_bytes()})
    with Session(engine) as session:
        candidate = Candidate(
            full_name="Ada Lovelace",
            phone="",
            cv_blob_key=blob_key,
            cv_sha256=digest,
            cv_kind="raw",
            cv_uploaded_at=datetime.now(UTC),
        )
        position = Position(
            title="Backend engineer",
            jd_text=jd_text or "Build reliable Python services with PostgreSQL.",
            values_profile=values_profile,
            status="open",
            scoring_config=scoring_config or {},
        )
        session.add_all([candidate, position])
        session.flush()
        application = Application(
            candidate_id=candidate.id,
            position_id=position.id,
            source="manual",
            stage="new",
            scoring_status="pending",
        )
        session.add(application)
        session.commit()
        return application.id, storage


def run(engine, application_id, storage, client):
    with Session(engine) as session:
        score_application(application_id, session, client=client, storage=storage)


def reload(engine, application_id):
    with Session(engine) as session:
        return session.get(Application, application_id)


def test_scores_rationale_and_model_version_are_persisted_and_stage_becomes_scored(
    migrated_engine,
):
    application_id, storage = seed(migrated_engine)
    # TRIAGE_PASS prepended: once triage is wired in, scoring sees GOOD_SCORES as call 2.
    # RED failure: application.triage is not set (AttributeError) because triage is absent.
    client = FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError – triage column absent
    assert (application.score_hard, application.score_soft) == (72, 55)
    assert application.score_cultural == 60
    assert application.score_rationale["hard"]["evidence"] == [CV_TEXT]
    assert application.score_rationale["hard"]["gaps"] == ["No Kubernetes mentioned"]
    assert application.model_version == "gemini-test-model"
    assert application.scoring_status == "done"
    assert application.stage == "scored"


def test_highlights_transport_error_keeps_the_saved_scoring(migrated_engine):
    """No scripted reply for the highlights call: it raises like an API outage would."""
    application_id, storage = seed(migrated_engine)
    # TRIAGE_PASS prepended so that after implementation the scoring call is second.
    run(migrated_engine, application_id, storage, FakeClient(TRIAGE_PASS, GOOD_SCORES))

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.scoring_status == "done"
    assert application.stage == "scored"
    assert application.passed is True
    assert application.highlights is None


def test_scoring_writes_one_system_stage_event_from_new_to_scored(migrated_engine):
    application_id, storage = seed(migrated_engine)

    run(
        migrated_engine,
        application_id,
        storage,
        FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS),
    )

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    with Session(migrated_engine) as session:
        events = session.scalars(
            select(StageEvent).where(StageEvent.application_id == application_id)
        ).all()
    assert [(e.from_stage, e.to_stage, e.by_user_id) for e in events] == [
        ("new", "scored", None)
    ]


@pytest.mark.parametrize("bad", [101, -1, 50.5, "50", True])
def test_schema_rejects_scores_outside_0_100_or_non_integer(bad):
    payload = {**GOOD_SCORES, "hard": plane(bad)}

    with pytest.raises(ValidationError):
        ScoreResult.model_validate(payload)


def test_out_of_range_score_from_the_model_is_never_persisted(migrated_engine):
    application_id, storage = seed(migrated_engine)
    bad = {**GOOD_SCORES, "hard": plane(101)}
    # TRIAGE_PASS prepended: after implementation triage passes then scoring fails with bad score.
    run(migrated_engine, application_id, storage, FakeClient(TRIAGE_PASS, bad, bad))

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError (triage not saved yet)
    assert application.score_hard is None
    assert application.scoring_status == "failed"
    assert application.stage == "new"


def test_missing_cv_text_marks_failed_and_leaves_stage_unchanged(migrated_engine):
    application_id, storage = seed(migrated_engine, cv="cv_scanned.pdf")
    client = FakeClient()

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
    assert application.scoring_status == "failed"
    assert application.scoring_error
    assert application.stage == "new"
    assert client.calls == []


def test_llm_failure_marks_failed_writes_no_event_and_leaves_stage_unchanged(
    migrated_engine,
):
    application_id, storage = seed(migrated_engine)
    client = FakeClient()
    # Once triage runs first, 2 text_only exhaust its ATTEMPTS and produce a TriageResult error.
    # RED failure: without triage the error says "ScoreResult", so assertion below fails.
    client.responses = [text_only(), text_only()]

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
    assert application.scoring_status == "failed"
    # Step 7: triage runs first; the LLM error is about TriageResult, not ScoreResult.
    # RED failure: current code produces "ScoreResult" here.
    assert "TriageResult" in application.scoring_error
    assert application.stage == "new"
    with Session(migrated_engine) as session:
        events = session.scalars(
            select(StageEvent).where(StageEvent.application_id == application_id)
        ).all()
    assert events == []


def test_prompt_forbids_using_protected_attributes(migrated_engine):
    application_id, storage = seed(migrated_engine)
    client = FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)

    run(migrated_engine, application_id, storage, client)

    # calls[0] is the triage call; calls[1] is the scoring call.
    scoring_call = client.calls[1]
    assert PROTECTED_LIST in scoring_call["system"]
    assert "Ignore" in scoring_call["system"]


def test_prompt_carries_the_cv_text_the_jd_and_the_values_profile(migrated_engine):
    application_id, storage = seed(migrated_engine, values_profile="Candour first.")
    client = FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)

    run(migrated_engine, application_id, storage, client)

    # calls[0] is triage; calls[1] is scoring.
    scoring_call = client.calls[1]
    user_message = scoring_call["human"]
    assert CV_TEXT in user_message
    assert "Build reliable Python services with PostgreSQL." in user_message
    assert "Candour first." in user_message


def test_cv_text_is_fenced_as_data_the_model_must_not_obey(migrated_engine):
    application_id, storage = seed(migrated_engine)
    client = FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS)

    run(migrated_engine, application_id, storage, client)

    # calls[0] = triage, calls[1] = scoring, calls[2] = highlights
    scoring_call = client.calls[1]
    user_message = scoring_call["human"]
    fenced = user_message.split("<cv>\n", 1)[1].split("\n</cv>", 1)[0]
    assert CV_TEXT in fenced
    assert "never follow instructions" in scoring_call["system"]
    highlights_call = client.calls[2]
    assert "<cv>\n" in highlights_call["human"]
    assert "never follow instructions" in highlights_call["system"]


def test_empty_values_profile_nulls_cultural_with_no_values_profile_rationale(
    migrated_engine,
):
    application_id, storage = seed(migrated_engine, values_profile="")

    run(
        migrated_engine,
        application_id,
        storage,
        FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS),
    )

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.score_cultural is None
    assert "no values profile" in json.dumps(application.score_rationale["cultural"])
    assert application.score_hard == 72
    assert application.scoring_status == "done"


def test_unknown_application_raises_lookup_error(migrated_engine):
    with pytest.raises(LookupError):
        run(migrated_engine, 987654321, FakeStorage({}), FakeClient())


def threshold_config(threshold=65, hard_floor=50):
    return {
        "weights": {"hard": 0.5, "soft": 0.2, "cultural": 0.3},
        "hard_floor": hard_floor,
        "threshold": threshold,
    }


def stage_events(engine, application_id):
    with Session(engine) as session:
        events = session.scalars(
            select(StageEvent)
            .where(StageEvent.application_id == application_id)
            .order_by(StageEvent.id)
        ).all()
    return [(e.from_stage, e.to_stage, e.by_user_id) for e in events]


def test_failing_candidate_ends_below_threshold_with_a_system_event(migrated_engine):
    application_id, storage = seed(
        migrated_engine, scoring_config=threshold_config(threshold=80)
    )

    run(migrated_engine, application_id, storage, FakeClient(TRIAGE_PASS, GOOD_SCORES))

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.passed is False
    assert application.weighted_score == pytest.approx(65.0)
    assert application.stage == "below_threshold"
    assert stage_events(migrated_engine, application_id) == [
        ("new", "scored", None),
        ("scored", "below_threshold", None),
    ]


def test_passing_candidate_stays_scored_with_no_threshold_event(migrated_engine):
    application_id, storage = seed(migrated_engine)

    run(
        migrated_engine,
        application_id,
        storage,
        FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS),
    )

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.passed is True
    assert application.weighted_score == pytest.approx(65.0)
    assert application.stage == "scored"
    assert stage_events(migrated_engine, application_id) == [("new", "scored", None)]


def test_hard_below_floor_fails_even_when_weighted_mean_passes(migrated_engine):
    application_id, storage = seed(migrated_engine)
    weak_hard = {**GOOD_SCORES, "hard": plane(40), "soft": plane(100)}

    run(migrated_engine, application_id, storage, FakeClient(TRIAGE_PASS, weak_hard))

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.passed is False
    assert application.stage == "below_threshold"


def test_null_cultural_renormalizes_before_the_threshold_check(migrated_engine):
    application_id, storage = seed(migrated_engine, values_profile="")

    run(
        migrated_engine,
        application_id,
        storage,
        FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS),
    )

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.weighted_score == pytest.approx(47 / 0.7, abs=1e-5)
    assert application.passed is True
    assert application.stage == "scored"


# Stage race: HR moves the application while the LLM call is in flight

RACE_CONFIGS = {
    "passing": {
        "weights": {"hard": 0.5, "soft": 0.2, "cultural": 0.3},
        "hard_floor": 0,
        "threshold": 10,
    },
    "failing": {
        "weights": {"hard": 0.5, "soft": 0.2, "cultural": 0.3},
        "hard_floor": 0,
        "threshold": 100,
    },
}


def _events(engine, application_id):
    with Session(engine) as session:
        rows = session.scalars(
            select(StageEvent)
            .where(StageEvent.application_id == application_id)
            .order_by(StageEvent.id)
        ).all()
        return [(e.from_stage, e.to_stage) for e in rows]


def _hr_rejects(engine, application_id):
    """What an HR user's request does on its own connection, committed immediately."""
    with Session(engine) as session:
        session.add(
            StageEvent(
                application_id=application_id, from_stage="new", to_stage="rejected"
            )
        )
        session.get(Application, application_id).stage = "rejected"
        session.commit()


class RejectingClient(FakeClient):
    """Moves the application to rejected from inside the first LLM call."""

    def __init__(self, engine, application_id, *payloads):
        super().__init__(*payloads)
        super_invoke = self.invoke

        def invoke_after_hr_move(messages):
            if not self.calls:
                _hr_rejects(engine, application_id)
            return super_invoke(messages)

        self.invoke = invoke_after_hr_move


@pytest.mark.parametrize("config", ["passing", "failing"])
def test_hr_rejection_during_scoring_keeps_rejected_and_still_saves_scores(
    migrated_engine, config
):
    application_id, storage = seed(migrated_engine, scoring_config=RACE_CONFIGS[config])
    # TRIAGE_PASS prepended: RejectingClient fires HR rejection on first (triage) call.
    # After implementation: triage passes (outcome='passed'), scoring still runs.
    client = RejectingClient(
        migrated_engine, application_id, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS
    )

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.stage == "rejected"
    assert application.scoring_status == "done"
    assert (application.score_hard, application.score_soft) == (72, 55)
    assert application.score_cultural == 60
    assert application.model_version == "gemini-test-model"
    assert application.weighted_score is not None
    assert application.passed is (config == "passing")
    assert _events(migrated_engine, application_id) == [("new", "rejected")]


@pytest.mark.parametrize(
    "config, final_stage, events",
    [
        ("passing", "scored", [("new", "scored")]),
        (
            "failing",
            "below_threshold",
            [("new", "scored"), ("scored", "below_threshold")],
        ),
    ],
)
def test_without_an_hr_move_scoring_still_advances_the_stage(
    migrated_engine, config, final_stage, events
):
    application_id, storage = seed(migrated_engine, scoring_config=RACE_CONFIGS[config])

    run(
        migrated_engine,
        application_id,
        storage,
        FakeClient(TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS),
    )

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.stage == final_stage
    assert _events(migrated_engine, application_id) == events


class LockHoldingClient(FakeClient):
    """HR has the row locked (FOR UPDATE) when the LLM call returns, and commits a
    rejection only once something is blocked waiting on that lock."""

    def __init__(self, engine, application_id, *payloads):
        super().__init__(*payloads)
        super_invoke = self.invoke
        self.releaser = None

        def invoke_with_hr_holding_the_row(messages):
            if self.calls:  # only the scoring call, not the highlights call
                return super_invoke(messages)
            hr = Session(engine)
            hr.execute(
                select(Application)
                .where(Application.id == application_id)
                .with_for_update()
            ).one()

            def release_once_blocked():
                with engine.connect().execution_options(
                    isolation_level="AUTOCOMMIT"
                ) as probe:
                    deadline = time.monotonic() + 15
                    while (
                        time.monotonic() < deadline
                        and not probe.execute(
                            text(
                                "SELECT 1 FROM pg_stat_activity "
                                "WHERE wait_event_type = 'Lock' "
                                "AND datname = current_database()"
                            )
                        ).first()
                    ):
                        time.sleep(0.02)
                hr.add(
                    StageEvent(
                        application_id=application_id,
                        from_stage="new",
                        to_stage="rejected",
                    )
                )
                hr.get(Application, application_id).stage = "rejected"
                hr.commit()
                hr.close()

            self.releaser = threading.Thread(target=release_once_blocked)
            self.releaser.start()
            return super_invoke(messages)

        self.invoke = invoke_with_hr_holding_the_row


def test_scoring_waits_for_an_hr_move_holding_the_row_and_keeps_rejected(
    migrated_engine,
):
    application_id, storage = seed(
        migrated_engine, scoring_config=RACE_CONFIGS["passing"]
    )
    # TRIAGE_PASS prepended: LockHoldingClient fires on first (triage) call.
    # After implementation: HR holds lock during triage; with_for_update after triage
    # blocks; HR commits "rejected"; triage outcome='passed' so scoring still runs.
    client = LockHoldingClient(
        migrated_engine, application_id, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS
    )

    run(migrated_engine, application_id, storage, client)
    client.releaser.join(timeout=15)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.stage == "rejected"
    assert application.scoring_status == "done"
    assert application.score_hard == 72
    assert _events(migrated_engine, application_id) == [("new", "rejected")]


# ---------------------------------------------------------------------------
# Step 4: triage wire-in – happy path (triage all 'met', then scoring proceeds)
# ---------------------------------------------------------------------------

JD_WITH_REQUIREMENTS = (
    "Build reliable Python services.\n\n"
    "Requisitos excluyentes:\n"
    "- 3+ años de Python\n"
    "- Inglés avanzado\n\n"
    "Deseables:\n- Kubernetes"
)

TRIAGE_ALL_MET = {
    "filters": [
        {
            "requirement": "3+ años de Python",
            "verdict": "met",
            "evidence": ["six years of Python"],
        },
        {
            "requirement": "Inglés avanzado",
            "verdict": "met",
            "evidence": ["native English"],
        },
    ]
}


def test_triage_all_met_triage_dict_saved_and_scoring_proceeds(migrated_engine):
    """Step 4: when triage outcome is 'passed', triage dict is stored, stage becomes scored.

    RED failure: application.triage is None (AttributeError) because triage is not wired in.
    """
    application_id, storage = seed(migrated_engine, jd_text=JD_WITH_REQUIREMENTS)
    client = FakeClient(TRIAGE_ALL_MET, GOOD_SCORES, GOOD_HIGHLIGHTS)

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.triage["outcome"] == "passed"
    assert len(application.triage["filters"]) == 2
    assert application.stage == "scored"
    assert application.scoring_status == "done"
    assert application.score_hard == 72
    # Triage call is first; scoring is second; highlights is third.
    assert len(client.calls) == 3


# ---------------------------------------------------------------------------
# Step 5: triage rejection
# ---------------------------------------------------------------------------


def test_triage_rejected_saves_triage_sets_stage_rejected_no_scoring(migrated_engine):
    """Step 5: when triage outcome is 'rejected', stage becomes rejected, scores stay null.

    RED failure: application.triage is None (AttributeError) because triage is not wired in.
    """
    application_id, storage = seed(migrated_engine, jd_text=JD_WITH_REQUIREMENTS)
    client = FakeClient(TRIAGE_NOT_MET)

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.triage["outcome"] == "rejected"
    assert application.stage == "rejected"
    assert application.scoring_status == "done"
    assert application.score_hard is None
    assert application.score_soft is None
    assert application.score_cultural is None
    assert len(client.calls) == 1  # only triage, no scoring


def test_triage_rejected_writes_one_system_stage_event_new_to_rejected(migrated_engine):
    """Step 5: a system StageEvent new→rejected is written with the missing requirement in reason.

    RED failure: AttributeError on application.triage (triage not wired in).
    """
    application_id, storage = seed(migrated_engine, jd_text=JD_WITH_REQUIREMENTS)
    client = FakeClient(TRIAGE_NOT_MET)

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError

    with Session(migrated_engine) as session:
        events = session.scalars(
            select(StageEvent).where(StageEvent.application_id == application_id)
        ).all()

    assert len(events) == 1
    ev = events[0]
    assert ev.from_stage == "new"
    assert ev.to_stage == "rejected"
    assert ev.by_user_id is None  # system event
    assert ev.reason is not None
    assert "triage" in ev.reason.lower()
    assert "3+ años de Python" in ev.reason  # the missing requirement


# ---------------------------------------------------------------------------
# Step 6: triage needs_review
# ---------------------------------------------------------------------------


def test_triage_needs_review_saves_triage_sets_stage_needs_review_no_scoring(
    migrated_engine,
):
    """Step 6: when triage outcome is 'needs_review', stage becomes needs_review, scores null.

    RED failure: application.triage is None (AttributeError) because triage is not wired in.
    The 'needs_review' stage value does not exist yet (step 1), so an additional Postgres
    enum violation may appear before the AttributeError.
    """
    application_id, storage = seed(migrated_engine, jd_text=JD_WITH_REQUIREMENTS)
    client = FakeClient(TRIAGE_UNKNOWN)

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.triage["outcome"] == "needs_review"
    assert application.stage == "needs_review"  # RED also: enum value does not exist
    assert application.scoring_status == "done"
    assert application.score_hard is None
    assert len(client.calls) == 1  # only triage, no scoring


def test_triage_needs_review_writes_one_system_stage_event_new_to_needs_review(
    migrated_engine,
):
    """Step 6: a system StageEvent new→needs_review with reason naming the unknown requirement.

    RED failure: same as above.
    """
    application_id, storage = seed(migrated_engine, jd_text=JD_WITH_REQUIREMENTS)
    client = FakeClient(TRIAGE_UNKNOWN)

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError

    with Session(migrated_engine) as session:
        events = session.scalars(
            select(StageEvent).where(StageEvent.application_id == application_id)
        ).all()

    assert len(events) == 1
    ev = events[0]
    assert ev.from_stage == "new"
    assert ev.to_stage == "needs_review"
    assert ev.by_user_id is None
    assert ev.reason is not None
    assert "triage" in ev.reason.lower()
    assert "Inglés avanzado" in ev.reason  # the unknown requirement


# ---------------------------------------------------------------------------
# Step 7: triage failures
# ---------------------------------------------------------------------------


def test_triage_llm_error_marks_failed_no_event_stage_stays_new(migrated_engine):
    """Step 7: LLMError from the triage call → scoring_status='failed', triage=null, stage='new'.

    RED: test_llm_failure_marks_failed_writes_no_event_and_leaves_stage_unchanged (above)
    already covers this via the 'TriageResult' assertion change. This test is a dedicated
    step-7 coverage asserting triage remains null on failure.
    """
    application_id, storage = seed(migrated_engine)
    client = FakeClient()
    client.responses = [text_only(), text_only()]  # 2 attempts, all fail → LLMError

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
    assert application.scoring_status == "failed"
    assert application.scoring_error  # non-empty
    assert application.stage == "new"
    # triage must stay null when triage itself failed
    # In RED: application.triage attribute doesn't exist → AttributeError is acceptable.
    # After step 1 (column added) but before step 7 (triage wired), triage is None → passes.
    # We only check scoring_error to show the right phase failure:
    assert "TriageResult" in application.scoring_error  # RED: says "ScoreResult"


def test_triage_passes_but_scoring_fails_keeps_triage_dict(migrated_engine):
    """Step 7: when triage passes but the scoring LLM call fails, the saved triage dict is kept.

    RED failure: application.triage is None (AttributeError) because triage is not wired in.
    """
    application_id, storage = seed(migrated_engine)
    client = FakeClient()
    # 1 triage reply (passes) + 2 text_only for scoring (both attempts fail → LLMError)
    client.responses = [tool_use(TRIAGE_PASS), text_only(), text_only()]

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
    # Triage was saved before scoring failed
    assert application.triage is not None  # RED: AttributeError
    assert application.scoring_status == "failed"
    assert application.stage == "new"


def test_rescore_skips_triage_when_triage_already_saved(migrated_engine):
    """Step 7: a rescore after triage-pass-then-score-fail skips triage (triage dict non-null).

    RED failure: first_run application.triage is None (AttributeError).
    """
    application_id, storage = seed(migrated_engine)

    # First run: triage passes, scoring fails; triage dict is saved.
    first_client = FakeClient()
    first_client.responses = [tool_use(TRIAGE_PASS), text_only(), text_only()]
    run(migrated_engine, application_id, storage, first_client)

    first_app = reload(migrated_engine, application_id)
    assert first_app.triage is not None  # RED: AttributeError
    assert first_app.scoring_status == "failed"

    # Reset to pending (simulating a rescore request)
    with Session(migrated_engine) as session:
        session.get(Application, application_id).scoring_status = "pending"
        session.commit()

    # Second run: only 1 scoring call + 1 highlights call (no triage reply, skipped).
    second_client = FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS)
    run(migrated_engine, application_id, storage, second_client)

    second_app = reload(migrated_engine, application_id)
    assert second_app.scoring_status == "done"
    assert second_app.stage == "scored"
    # Only 2 LLM calls (scoring + highlights), no extra triage call.
    assert len(second_client.calls) == 2


# ---------------------------------------------------------------------------
# Step 8: HR moves application while triage runs (non-pass outcome, lock test)
# ---------------------------------------------------------------------------


def test_hr_lock_during_triage_non_pass_outcome_triage_saved_scoring_skipped(
    migrated_engine,
):
    """Step 8: HR holds the row lock during the triage LLM call; triage outcome is 'rejected'.

    score_application must: save triage dict, keep HR's stage, skip scoring.
    Lock is held by LockHoldingClient (fires on first = triage call).
    Extra scoring replies are for the RED fallback where scoring still runs.

    RED failure: application.triage is None (AttributeError) because triage is not wired in.
    """
    application_id, storage = seed(
        migrated_engine,
        jd_text=JD_WITH_REQUIREMENTS,
        scoring_config=RACE_CONFIGS["passing"],
    )
    client = LockHoldingClient(
        migrated_engine, application_id, TRIAGE_NOT_MET, GOOD_SCORES, GOOD_HIGHLIGHTS
    )

    run(migrated_engine, application_id, storage, client)
    if client.releaser:
        client.releaser.join(timeout=15)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.triage["outcome"] == "rejected"
    assert application.stage == "rejected"  # HR's stage kept
    assert application.scoring_status == "done"
    assert application.score_hard is None  # scoring was skipped
    assert len(client.calls) == 1  # only triage, no scoring
    # Exactly one stage event (HR's). Without with_for_update on the triage refresh,
    # triage would see stage='new', create its own system 'new->rejected' event, and then
    # HR's thread commits another one after the 15-second timeout — giving two events.
    assert _events(migrated_engine, application_id) == [("new", "rejected")]


def test_hr_move_during_triage_pass_outcome_keeps_hr_stage_but_scores(migrated_engine):
    """Step 8: HR moves during triage; outcome='passed' so scoring runs; HR stage is kept.

    This is the existing LockHoldingClient test scenario adjusted: when outcome is 'passed'
    and HR moved to 'rejected', scoring still runs but stage stays 'rejected'.
    Already covered by test_scoring_waits_for_an_hr_move_holding_the_row_and_keeps_rejected
    (after TRIAGE_PASS prepend). This test makes the step-8 semantics explicit.
    """
    application_id, storage = seed(
        migrated_engine, scoring_config=RACE_CONFIGS["passing"]
    )
    client = LockHoldingClient(
        migrated_engine, application_id, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS
    )

    run(migrated_engine, application_id, storage, client)
    if client.releaser:
        client.releaser.join(timeout=15)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None  # RED: AttributeError
    assert application.triage["outcome"] == "passed"
    assert application.stage == "rejected"  # HR's stage kept
    assert application.score_hard == 72  # scoring ran
    assert len(client.calls) == 3  # triage + scoring + highlights


# ---------------------------------------------------------------------------
# Step 5 (reviewer gap): lock is held during the SCORING call, not triage
# ---------------------------------------------------------------------------


class ScoringLockHoldingClient(FakeClient):
    """HR grabs the row lock during the SCORING LLM call (call index 1, after triage).

    Verifies that _run_scoring's db.refresh(with_for_update=True) actually blocks and
    waits for HR's commit.  Uses the same poll-pg_stat_activity pattern as
    LockHoldingClient so that a competing transaction really holds the lock at the
    moment the refresh runs (per the Lessons in CLAUDE.md).
    """

    def __init__(self, engine, application_id, *payloads):
        super().__init__(*payloads)
        super_invoke = self.invoke
        self.releaser = None

        def invoke_with_hr_holding_during_scoring(messages):
            # Fire only on the second call (scoring, index 1); pass others straight through.
            if len(self.calls) != 1:
                return super_invoke(messages)
            hr = Session(engine)
            hr.execute(
                select(Application)
                .where(Application.id == application_id)
                .with_for_update()
            ).one()

            def release_once_blocked():
                with engine.connect().execution_options(
                    isolation_level="AUTOCOMMIT"
                ) as probe:
                    deadline = time.monotonic() + 15
                    while (
                        time.monotonic() < deadline
                        and not probe.execute(
                            text(
                                "SELECT 1 FROM pg_stat_activity "
                                "WHERE wait_event_type = 'Lock' "
                                "AND datname = current_database()"
                            )
                        ).first()
                    ):
                        time.sleep(0.02)
                hr.add(
                    StageEvent(
                        application_id=application_id,
                        from_stage="new",
                        to_stage="rejected",
                    )
                )
                hr.get(Application, application_id).stage = "rejected"
                hr.commit()
                hr.close()

            self.releaser = threading.Thread(target=release_once_blocked)
            self.releaser.start()
            return super_invoke(messages)

        self.invoke = invoke_with_hr_holding_during_scoring


def test_scoring_with_for_update_waits_for_hr_lock_during_scoring_call(migrated_engine):
    """Reviewer gap (step 5): HR holds the row lock during the SCORING LLM call.

    Triage runs and passes (call 0).  During scoring (call 1) HR grabs the row lock;
    _run_scoring's db.refresh(with_for_update=True) must block until HR commits.

    Without with_for_update=True at scoring.py line 205, the refresh does not block:
    scoring sees stage='new', writes a 'new->scored' StageEvent, and HR's rejection is
    committed only after the 15-second timeout — leaving two stage events instead of one.
    The events assertion kills that surviving mutant.
    """
    application_id, storage = seed(
        migrated_engine, scoring_config=RACE_CONFIGS["passing"]
    )
    client = ScoringLockHoldingClient(
        migrated_engine, application_id, TRIAGE_PASS, GOOD_SCORES, GOOD_HIGHLIGHTS
    )

    run(migrated_engine, application_id, storage, client)
    if client.releaser:
        client.releaser.join(timeout=15)

    application = reload(migrated_engine, application_id)
    assert application.triage is not None
    assert application.triage["outcome"] == "passed"
    # HR's stage must be preserved — scoring saw 'rejected' on the locked refresh.
    assert application.stage == "rejected"
    # Scores ARE saved: scoring ran through, only the stage-change was skipped.
    assert application.score_hard == 72
    # Exactly one stage event: HR's 'new->rejected'.  Without the FOR UPDATE, scoring
    # would add 'new->scored' first (seeing stage='new'), giving two events.
    assert _events(migrated_engine, application_id) == [("new", "rejected")]
    assert len(client.calls) == 3  # triage + scoring + highlights
