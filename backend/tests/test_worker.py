import threading
import time
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from test_scoring import (
    GOOD_HIGHLIGHTS,
    GOOD_SCORES,
    FakeClient,
    FakeMessages,
    FakeStorage,
    reload,
    seed,
    tool_use,
)

from app.models import Application, StageEvent
from app.worker import main


class SlowMessages(FakeMessages):
    """Adds latency to each call so concurrent workers overlap in time."""

    def create(self, **kwargs):
        time.sleep(0.02)
        return super().create(**kwargs)


# Fails the threshold, so scoring makes exactly one LLM call (no highlights call).
FAILS_THRESHOLD = {"threshold": 100}


def _scored_events(engine, application_id):
    with Session(engine) as session:
        return session.scalars(
            select(StageEvent).where(
                StageEvent.application_id == application_id,
                StageEvent.to_stage == "scored",
            )
        ).all()


def test_once_drains_every_pending_application_then_exits_zero(migrated_engine):
    seeded = [seed(migrated_engine, scoring_config=FAILS_THRESHOLD) for _ in range(3)]
    storage = seeded[0][1]
    for _, other_storage in seeded:
        storage.blobs.update(other_storage.blobs)
    client = FakeClient(*[GOOD_SCORES] * 3)

    exit_code = main(
        ["--once"],
        session_factory=sessionmaker(migrated_engine),
        client=client,
        storage=storage,
    )

    assert exit_code == 0
    assert len(client.calls) == 3
    for application_id, _ in seeded:
        assert reload(migrated_engine, application_id).scoring_status == "done"


def test_worker_scores_a_pending_new_application(migrated_engine):
    application_id, storage = seed(migrated_engine)

    main(
        ["--once"],
        session_factory=sessionmaker(migrated_engine),
        client=FakeClient(GOOD_SCORES),
        storage=storage,
    )

    application = reload(migrated_engine, application_id)
    assert application.scoring_status == "done"
    assert application.stage == "scored"
    assert application.score_hard == 72


def test_concurrent_workers_score_each_application_exactly_once(migrated_engine):
    count = 12
    seeded = [
        seed(migrated_engine, scoring_config=FAILS_THRESHOLD) for _ in range(count)
    ]
    storage = seeded[0][1]
    for _, other_storage in seeded:
        storage.blobs.update(other_storage.blobs)
    client = SimpleNamespace(
        messages=SlowMessages([tool_use(GOOD_SCORES) for _ in range(count)])
    )
    factory = sessionmaker(migrated_engine)
    workers = [
        threading.Thread(
            target=lambda: main(
                ["--once"], session_factory=factory, client=client, storage=storage
            )
        )
        for _ in range(3)
    ]

    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    assert len(client.messages.calls) == count
    for application_id, _ in seeded:
        assert reload(migrated_engine, application_id).scoring_status == "done"
        assert len(_scored_events(migrated_engine, application_id)) == 1


def test_only_pending_applications_still_at_new_are_claimed(migrated_engine):
    rescored_id, storage = seed(migrated_engine)
    with Session(migrated_engine) as session:
        application = session.get(Application, rescored_id)
        application.scoring_status = "pending"
        application.stage = "shortlisted"
        session.commit()
    client = FakeClient()

    main(
        ["--once"],
        session_factory=sessionmaker(migrated_engine),
        client=client,
        storage=storage,
    )

    assert client.calls == []
    application = reload(migrated_engine, rescored_id)
    assert (application.scoring_status, application.stage) == ("pending", "shortlisted")


def test_unexpected_error_marks_the_application_failed_and_keeps_its_stage(
    migrated_engine,
):
    application_id, storage = seed(migrated_engine)
    storage.blobs[next(iter(storage.blobs))] = b"not a pdf or docx"

    main(
        ["--once"],
        session_factory=sessionmaker(migrated_engine),
        client=FakeClient(),
        storage=storage,
    )

    application = reload(migrated_engine, application_id)
    assert application.scoring_status == "failed"
    assert "unsupported CV format" in application.scoring_error
    assert application.stage == "new"


# Step 1: drain() public API


def test_drain_scores_all_pending_new_applications(migrated_engine):
    """drain() must process every pending-new row; a second call must make no LLM calls."""
    from app.worker import (
        drain,  # ImportError is the expected RED failure for this step
    )

    seeded = [seed(migrated_engine) for _ in range(2)]
    merged_storage = FakeStorage({})
    for _, s in seeded:
        merged_storage.blobs.update(s.blobs)
    # 2 applications × (scoring call + highlights call) = 4 scripted responses
    client = FakeClient(GOOD_SCORES, GOOD_HIGHLIGHTS, GOOD_SCORES, GOOD_HIGHLIGHTS)

    drain(sessionmaker(migrated_engine), client=client, storage=merged_storage)

    for application_id, _ in seeded:
        row = reload(migrated_engine, application_id)
        assert row.scoring_status == "done"
        assert row.stage in ("scored", "below_threshold")

    # Second drain: queue is empty; no further LLM calls
    calls_after_first = len(client.calls)
    drain(sessionmaker(migrated_engine), client=client, storage=merged_storage)
    assert len(client.calls) == calls_after_first, "second drain must make no LLM calls"
