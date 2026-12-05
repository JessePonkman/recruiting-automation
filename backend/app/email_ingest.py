"""Worker: turn CVs sent to an HR inbox into candidates, via the same store_cv path as the upload endpoints.

Run: python -m app.email_ingest [--once] [--every SECONDS]
"""

import argparse
import email
import imaplib
import io
import logging
import ssl
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from email.header import decode_header, make_header
from email.utils import parseaddr
from typing import Self

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import session_maker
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


def _ingest_message(db: Session, storage, item: MailItem) -> bool:
    """Store every usable CV in the message. True if at least one was stored or was already a candidate."""
    msg = email.message_from_bytes(item.raw)
    name, address = parseaddr(msg.get("From", ""))
    full_name = str(make_header(decode_header(name)))
    handled = False
    for part in msg.walk():
        filename = part.get_filename()
        if part.is_multipart() or not filename:
            continue
        upload = UploadFile(
            file=io.BytesIO(part.get_payload(decode=True) or b""), filename=filename
        )
        try:
            store_cv(db, storage, upload, full_name, address)
        except DuplicateCv as e:
            log.info(
                "message %s: %s is a duplicate of candidate %s, skipped",
                item.uid,
                filename,
                e.candidate_id,
            )
        except CvRejected as e:
            log.info("message %s: %s skipped (%s)", item.uid, filename, e.reason)
            continue
        handled = True
    if not handled:
        log.info("message %s: no usable PDF/DOCX attachment, left unread", item.uid)
    return handled


def ingest_email(db: Session, storage, mailbox) -> None:
    """One poll. A message is marked read only once its CV is stored or known; anything else stays unread."""
    for item in mailbox.unread():
        try:
            handled = _ingest_message(db, storage, item)
        except Exception:
            db.rollback()
            log.exception("message %s failed, left unread for the next poll", item.uid)
            continue
        if handled:
            mailbox.mark_read(item.uid)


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
