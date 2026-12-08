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
            jd_text="Build reliable Python services with PostgreSQL.",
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
    client = FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS)

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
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

    run(migrated_engine, application_id, storage, FakeClient(GOOD_SCORES))

    application = reload(migrated_engine, application_id)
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
        FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS),
    )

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

    run(migrated_engine, application_id, storage, FakeClient(bad, bad))

    application = reload(migrated_engine, application_id)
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
    client.responses = [text_only(), text_only()]

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
    assert application.scoring_status == "failed"
    assert "ScoreResult" in application.scoring_error
    assert application.stage == "new"
    with Session(migrated_engine) as session:
        events = session.scalars(
            select(StageEvent).where(StageEvent.application_id == application_id)
        ).all()
    assert events == []


def test_prompt_forbids_using_protected_attributes(migrated_engine):
    application_id, storage = seed(migrated_engine)
    client = FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS)

    run(migrated_engine, application_id, storage, client)

    call = client.calls[0]
    assert PROTECTED_LIST in call["system"]
    assert "Ignore" in call["system"]


def test_prompt_carries_the_cv_text_the_jd_and_the_values_profile(migrated_engine):
    application_id, storage = seed(migrated_engine, values_profile="Candour first.")
    client = FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS)

    run(migrated_engine, application_id, storage, client)

    call = client.calls[0]
    user_message = call["human"]
    assert CV_TEXT in user_message
    assert "Build reliable Python services with PostgreSQL." in user_message
    assert "Candour first." in user_message


def test_cv_text_is_fenced_as_data_the_model_must_not_obey(migrated_engine):
    application_id, storage = seed(migrated_engine)
    client = FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS)

    run(migrated_engine, application_id, storage, client)

    call = client.calls[0]
    user_message = call["human"]
    fenced = user_message.split("<cv>\n", 1)[1].split("\n</cv>", 1)[0]
    assert CV_TEXT in fenced
    assert "never follow instructions" in call["system"]
    highlights_call = client.calls[1]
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
        FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS),
    )

    application = reload(migrated_engine, application_id)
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

    run(migrated_engine, application_id, storage, FakeClient(GOOD_SCORES))

    application = reload(migrated_engine, application_id)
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
        FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS),
    )

    application = reload(migrated_engine, application_id)
    assert application.passed is True
    assert application.weighted_score == pytest.approx(65.0)
    assert application.stage == "scored"
    assert stage_events(migrated_engine, application_id) == [("new", "scored", None)]


def test_hard_below_floor_fails_even_when_weighted_mean_passes(migrated_engine):
    application_id, storage = seed(migrated_engine)
    weak_hard = {**GOOD_SCORES, "hard": plane(40), "soft": plane(100)}

    run(migrated_engine, application_id, storage, FakeClient(weak_hard))

    application = reload(migrated_engine, application_id)
    assert application.passed is False
    assert application.stage == "below_threshold"


def test_null_cultural_renormalizes_before_the_threshold_check(migrated_engine):
    application_id, storage = seed(migrated_engine, values_profile="")

    run(
        migrated_engine,
        application_id,
        storage,
        FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS),
    )

    application = reload(migrated_engine, application_id)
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
    client = RejectingClient(
        migrated_engine, application_id, GOOD_SCORES, GOOD_HIGHLIGHTS
    )

    run(migrated_engine, application_id, storage, client)

    application = reload(migrated_engine, application_id)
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
        FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS),
    )

    assert reload(migrated_engine, application_id).stage == final_stage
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
    client = LockHoldingClient(
        migrated_engine, application_id, GOOD_SCORES, GOOD_HIGHLIGHTS
    )

    run(migrated_engine, application_id, storage, client)
    client.releaser.join(timeout=15)

    application = reload(migrated_engine, application_id)
    assert application.stage == "rejected"
    assert application.scoring_status == "done"
    assert application.score_hard == 72
    assert _events(migrated_engine, application_id) == [("new", "rejected")]
