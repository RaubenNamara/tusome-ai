"""Import published eNotes and the curriculum from Tusome (eSpace).

    .venv\\Scripts\\python scripts\\import_tusome.py

Needs TUSOME_DB_URL in backend/.env, for example
    TUSOME_DB_URL=mysql+pymysql://root@127.0.0.1:3306/espace
Read-only: nothing in Tusome is changed. Safe to run again: changed eNotes
are refreshed and unpublished or deleted ones are removed.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings  # noqa: E402
from app.db import create_tables, new_session  # noqa: E402
from app.integrations.tusome import connect, run_import  # noqa: E402


def main() -> int:
    url = get_settings().tusome_db_url
    if not url:
        print("Set TUSOME_DB_URL in backend/.env first.")
        return 1
    create_tables()
    conn = connect(url)
    try:
        with new_session() as db:
            rep = run_import(db, conn)
    finally:
        conn.close()
    print(
        f"Notes: {rep.notes_added} added, {rep.notes_updated} updated, {rep.notes_removed} removed"
        f" ({rep.notes_skipped_empty} published topics had no text yet, {rep.notes_skipped_copies} were identical copies).\n"
        f"Curriculum: {rep.curriculum_topics} topics."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
