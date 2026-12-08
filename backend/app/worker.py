import argparse
import time

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db import session_maker
from app.models import Application
from app.scoring import score_application


def claim(db: Session) -> int | None:
    """Marks the oldest pending application still at 'new' as running and returns its id.

    SKIP LOCKED lets concurrent workers pass over a row another worker is claiming.
    Only 'new' is claimed: re-scoring a later stage would move it backwards.
    """
    application_id = db.scalar(
        select(Application.id)
        .where(Application.scoring_status == "pending", Application.stage == "new")
        .order_by(Application.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if application_id is not None:
        db.get(Application, application_id).scoring_status = "running"
        db.commit()
    return application_id


def process_one(session_factory: sessionmaker, *, client=None, storage=None) -> bool:
    """Scores one claimed application. Returns False when there was nothing to claim."""
    with session_factory() as db:
        application_id = claim(db)
        if application_id is None:
            return False
        try:
            score_application(application_id, db, client=client, storage=storage)
        except Exception as exc:  # noqa: BLE001 - any failure must leave the row out of running
            # ponytail: any unexpected error is recorded as failed so one bad CV cannot leave a row in running
            db.rollback()
            application = db.get(Application, application_id)
            application.scoring_status = "failed"
            application.scoring_error = str(exc)
            db.commit()
    return True


def drain(session_factory: sessionmaker, *, client=None, storage=None) -> None:
    """Calls process_one until the queue is empty."""
    while process_one(session_factory, client=client, storage=storage):
        pass


def main(
    argv: list[str] | None = None, *, session_factory=None, client=None, storage=None
) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.worker")
    parser.add_argument(
        "--once", action="store_true", help="score until the queue is empty, then exit"
    )
    parser.add_argument(
        "--every", type=float, default=5.0, help="seconds to sleep when idle"
    )
    args = parser.parse_args(argv)
    factory = session_factory or session_maker()
    while True:
        drain(factory, client=client, storage=storage)
        if args.once:
            return 0
        time.sleep(args.every)


if __name__ == "__main__":
    raise SystemExit(main())
