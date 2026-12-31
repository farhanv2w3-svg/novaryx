"""Delete test accounts whose email ends with @novaryx.test (and their projects).

Safe by design:
- Only emails with the exact suffix @novaryx.test are selected. No other user is touched.
- Dry run by default. Pass --yes to delete.
- Prints the emails, roles and project counts it removes (never passwords or tokens).

Usage (from the backend folder):
    .venv\\Scripts\\python cleanup_test_users.py          # show what would be removed
    .venv\\Scripts\\python cleanup_test_users.py --yes    # delete them
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import session_scope  # noqa: E402
from app.models import Project, User  # noqa: E402

TEST_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@novaryx\.test$", re.IGNORECASE)


def main() -> int:
    parser = argparse.ArgumentParser(description="Delete NOVARYX test users (@novaryx.test only).")
    parser.add_argument("--yes", action="store_true", help="Actually delete the matching users and their projects.")
    args = parser.parse_args()

    settings = get_settings()
    print(f"Database: {settings.db_path}")

    with session_scope() as session:
        users = list(session.scalars(select(User).order_by(User.id)))
        targets = [u for u in users if TEST_EMAIL_RE.match(u.email or "")]
        if not targets:
            print("No @novaryx.test users found. Nothing to do.")
            return 0

        for user in targets:
            projects = list(session.scalars(select(Project).where(Project.user_id == user.id)))
            print(f"  user id={user.id} email={user.email} role={user.role} projects={len(projects)}")
            if args.yes:
                for project in projects:
                    session.delete(project)
                session.flush()
                session.delete(user)

        if not args.yes:
            print(f"Dry run: {len(targets)} user(s) would be deleted. Re-run with --yes to delete them.")
            return 0

    print(f"Deleted {len(targets)} test user(s) and their projects.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
