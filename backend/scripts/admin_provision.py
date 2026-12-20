"""Grant or revoke admin access using trusted shell and database access."""

import argparse
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models.user import User


def set_admin_status(db: Session, email: str, enabled: bool) -> bool:
    """Set an existing account's admin status; return whether it changed."""
    normalized_email = email.strip().casefold()
    if not normalized_email:
        raise ValueError("An account email is required.")

    user = db.scalar(select(User).where(func.lower(User.email) == normalized_email))
    if user is None:
        raise ValueError("No account exists for that email. The CLI does not create accounts.")
    if user.is_admin is enabled:
        return False

    user.admin_granted = enabled
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    return True


def confirmation_phrase(action: str, email: str) -> str:
    return f"{action.upper()} {email.strip()}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("grant", "revoke"))
    parser.add_argument("email", help="Email of an existing account")
    args = parser.parse_args(argv)
    phrase = confirmation_phrase(args.action, args.email)

    try:
        confirmation = input(f"Type '{phrase}' to continue: ")
    except EOFError:
        print("Confirmation was not provided; no changes were made.")
        return 1
    if confirmation != phrase:
        print("Confirmation did not match; no changes were made.")
        return 1

    with SessionLocal() as db:
        try:
            changed = set_admin_status(db, args.email, enabled=args.action == "grant")
        except ValueError as error:
            print(str(error))
            return 1

    state = "admin" if args.action == "grant" else "non-admin"
    result = "updated" if changed else "already had that status"
    print(f"{args.email.strip()} {result} ({state}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
