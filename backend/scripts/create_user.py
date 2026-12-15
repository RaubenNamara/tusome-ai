"""Create a Tusome AI user from the command line.

    .venv\\Scripts\\python scripts\\create_user.py <username> <role> "<Full Name>"

The password is asked for (not shown). Roles: student, teacher, hod, admin.
"""

import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402

from app.db import create_tables, new_session  # noqa: E402
from app.models import Role, User  # noqa: E402
from app.security import hash_password  # noqa: E402


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__)
        return 1
    username, role, full_name = sys.argv[1], sys.argv[2], sys.argv[3]
    if role not in {r.value for r in Role}:
        print("Role must be one of: student, teacher, hod, admin")
        return 1
    password = getpass.getpass("Password (min 8 characters): ")
    if len(password) < 8 or password != getpass.getpass("Repeat password: "):
        print("Passwords too short or do not match")
        return 1
    create_tables()
    with new_session() as db:
        if db.scalar(select(User.id).where(func.lower(User.username) == username.lower())):
            print(f"User {username} already exists")
            return 1
        db.add(User(username=username, full_name=full_name, role=role, password_hash=hash_password(password)))
        db.commit()
    print(f"Created {role} {username}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
