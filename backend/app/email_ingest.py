"""Worker: turn CVs sent to an HR inbox into candidates, via the same store_cv path as the upload endpoints.

The subject line drives position matching: for every open position whose title appears as
whole words (case-insensitive, whitespace-collapsed) in the email subject, one application
is opened with source=email and scored with worker.drain.  A subject that matches no open
position keeps the candidate-only behaviour.

Run: python -m app.email_ingest [--once] [--every SECONDS]
"""

import argparse
import email
import imaplib
import io
import logging
import re
import ssl
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from email.header import decode_header, make_header
from email.utils import parseaddr
from typing import Self

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import session_maker
from app.models import Application, Position, StageEvent
from app.routers.candidates import CvRejected, DuplicateCv, get_storage, store_cv

log = logging.getLogger(__name__)


@dataclass
class MailItem:
    uid: str
    raw: bytes


class ImapMailbox:
    """Unread messages in one IMAP folder. Use as a context manager; app passwords only."""

    def __init__(self, host: str, user: str, password: str, folder: str):
        self.host = host
        self.user = user
        self.password = password
        self.folder = folder
        self._conn = None

    def __enter__(self) -> Self:
        self._conn = imaplib.IMAP4_SSL(  # looked up at call time
            self.host, ssl_context=ssl.create_default_context()
        )
        self._conn.login(self.user, self.password)
        self._conn.select(self.folder)
        return self

    def __exit__(self, *exc_info) -> None:
        self._conn.logout()

    def unread(self) -> Iterator[MailItem]:
        _, data = self._conn.uid("SEARCH", None, "UNSEEN")
        for raw_uid in (data[0] or b"").split():
            uid = raw_uid.decode()
            # BODY.PEEK so fetching does not mark the message read; mark_read does that on purpose.
            _, fetched = self._conn.uid("FETCH", uid, "(BODY.PEEK[])")
            if not fetched or not isinstance(fetched[0], tuple):
                logging.getLogger(__name__).warning(
                    "message uid %s vanished before fetch; skipping", uid
                )
                continue
            yield MailItem(uid=uid, raw=fetched[0][1])

    def mark_read(self, uid: str) -> None:
        self._conn.uid("STORE", uid, "+FLAGS", "\\Seen")


def mailbox_from_settings(settings: Settings) -> ImapMailbox:
    required = ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD")
    missing = [n for n in required if not getattr(settings, n)]
    if missing:
        raise ValueError(
            f"email ingestion needs {', '.join(missing)} set in the environment"
        )
    return ImapMailbox(
        settings.IMAP_HOST,
        settings.IMAP_USER,
        settings.IMAP_PASSWORD,
        settings.IMAP_FOLDER,
    )


def _sender(message) -> tuple[str, str]:
    name, address = parseaddr(message.get("From", ""))
    return str(make_header(decode_header(name))), address


def _decode_subject(message) -> str | None:
    """Return the decoded Subject header or None if absent.

    Falls back to the raw header string on LookupError (unknown charset) or
    UnicodeDecodeError (bad encoded bytes) so the mail is still marked read.
    """
    raw = message.get("Subject")
    if raw is None:
        return None
    try:
        return str(make_header(decode_header(raw)))
    except (LookupError, UnicodeDecodeError):
        return raw


def _normalize(text: str) -> str:
    """Casefold and collapse all whitespace runs to a single space."""
    return re.sub(r"\s+", " ", text.casefold()).strip()


def _match_positions(db: Session, subject: str | None) -> list[Position]:
    """Return every Position whose title appears as whole words in the subject."""
    if not subject:
        return []
    normalized_subject = _normalize(subject)
    if not normalized_subject:
        return []
    positions = list(db.scalars(select(Position)))
    matched = []
    for position in positions:
        normalized_title = _normalize(position.title)
        pattern = r"(?<!\w)" + re.escape(normalized_title) + r"(?!\w)"
        if re.search(pattern, normalized_subject):
            matched.append(position)
    return matched


def _stored_candidate_ids(db: Session, storage, message, item: MailItem) -> list[int]:
    full_name, address = _sender(message)
    found: list[int] = []
    for part in message.walk():
        filename = part.get_filename()
        if part.is_multipart() or not filename:
            continue
        upload = UploadFile(
            file=io.BytesIO(part.get_payload(decode=True) or b""), filename=filename
        )
        try:
            candidate = store_cv(db, storage, upload, full_name, address)
        except DuplicateCv as exc:
            log.info(
                "message %s: %s is a duplicate of candidate %s, skipped",
                item.uid,
                filename,
                exc.candidate_id,
            )
            found.append(exc.candidate_id)
        except CvRejected as exc:
            log.info("message %s: %s skipped (%s)", item.uid, filename, exc.reason)
        else:
            found.append(candidate.id)
    return found


def _open_application(
    db: Session, candidate_id: int, position: Position, uid: str
) -> bool:
    application = Application(
        candidate_id=candidate_id,
        position_id=position.id,
        source="email",
        referrer=None,
        stage="new",
        scoring_status="pending",
    )
    try:
        db.add(application)
        db.flush()
        db.add(
            StageEvent(application_id=application.id, to_stage="new", by_user_id=None)
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        log.info(
            "message %s: application already exists for candidate %s and position %s",
            uid,
            candidate_id,
            position.id,
        )
        return False
    return True


def _filter_positions(matched: list[Position], uid: str) -> list[Position]:
    """Log closed matches and return only the open ones."""
    open_positions = []
    for position in matched:
        if position.status == "closed":
            log.info(
                "message %s: position %s is closed, no application created",
                uid,
                position.id,
            )
        else:
            open_positions.append(position)
    return open_positions


def _open_for_message(db: Session, message, candidate_ids: list[int], uid: str) -> bool:
    subject = _decode_subject(message)
    matched = _match_positions(db, subject)
    if not matched:
        log.info("message %s: no position matched the subject", uid)
        return False
    open_positions = _filter_positions(matched, uid)
    opened = False
    seen: set[int] = set()
    for candidate_id in candidate_ids:
        if candidate_id in seen:
            continue
        seen.add(candidate_id)
        for position in open_positions:
            if _open_application(db, candidate_id, position, uid):
                opened = True
    return opened


def _ingest_message(db: Session, storage, item: MailItem) -> tuple[bool, bool]:
    """Store every usable CV. Returns (handled, opened an application)."""
    message = email.message_from_bytes(item.raw)
    candidate_ids = _stored_candidate_ids(db, storage, message, item)
    if not candidate_ids:
        log.info("message %s: no usable PDF/DOCX attachment, left unread", item.uid)
        return False, False
    return True, _open_for_message(db, message, candidate_ids, item.uid)


def _score_opened(db: Session, storage) -> None:
    from app.worker import drain

    drain(sessionmaker(bind=db.get_bind()), storage=storage)


def ingest_email(db: Session, storage, mailbox) -> None:
    """One poll. A message is marked read only once its CV is stored or known; anything else stays unread."""
    opened_any = False
    for item in mailbox.unread():
        try:
            handled, opened = _ingest_message(db, storage, item)
        except Exception:
            db.rollback()
            log.exception("message %s failed, left unread for the next poll", item.uid)
            continue
        opened_any = opened_any or opened
        if handled:
            mailbox.mark_read(item.uid)
    if opened_any:
        _score_opened(db, storage)


def main(argv=None, *, session_factory=None, storage=None, sleep=time.sleep) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.email_ingest", description="Ingest CVs from an IMAP inbox."
    )
    parser.add_argument("--once", action="store_true", help="poll once and exit")
    parser.add_argument(
        "--every", type=float, default=60, help="seconds between polls (default 60)"
    )
    args = parser.parse_args(argv)

    try:
        mailbox = mailbox_from_settings(Settings())
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    make_session = session_factory or session_maker()
    blob_storage = storage or get_storage()
    while True:
        code = 0
        try:
            with mailbox, make_session() as db:
                ingest_email(db, blob_storage, mailbox)
        except (imaplib.IMAP4.error, OSError) as e:
            log.error("poll failed, will retry: %s", e)
            code = 1
        if args.once:
            return code
        sleep(args.every)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())
