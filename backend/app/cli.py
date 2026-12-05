import argparse
import getpass
import sys

from sqlalchemy import select

from app.auth import hash_password, normalize_email
from app.db import session_maker
from app.models import User


def _read_password(prompt: str) -> str:
    # Hidden input on a terminal; plain stdin when piped (getpass would read /dev/tty instead).
    if sys.stdin.isatty():
        return getpass.getpass(prompt)
    return sys.stdin.readline().rstrip("\n")


def main(argv: list[str] | None = None, *, session_factory=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser(
        "create_user", help="create an HR user; there is no self-signup"
    )
    create.add_argument("email")
    args = parser.parse_args(argv)

    email = normalize_email(args.email)
    password = _read_password("Password: ")
    if not password:
        print("Password must not be empty; no user created.", file=sys.stderr)
        return 1
    if password != _read_password("Repeat password: "):
        print("Passwords do not match; no user created.", file=sys.stderr)
        return 1

    make_session = session_factory or session_maker()
    with make_session() as session:
        if session.scalars(select(User).where(User.email == email)).first() is not None:
            print(f"A user with email {email} already exists.", file=sys.stderr)
            return 1
        session.add(User(email=email, password_hash=hash_password(password)))
        session.commit()
    print(f"Created user {email}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
