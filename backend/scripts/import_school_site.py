"""Refreshes what Tusome AI knows about the school from its public website, at once.

The API also does this by itself every SCHOOL_REFRESH_HOURS while it runs (see app/ai/school_site.py
for what is read: only what the website shows the public, from its live database).

    .venv/Scripts/python.exe scripts/import_school_site.py            # about.md + the website
    .venv/Scripts/python.exe scripts/import_school_site.py --offline  # about.md only
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.ai import school_site  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import create_tables  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--site", default=get_settings().school_site_url, help="the school's website (default SCHOOL_SITE_URL)")
    ap.add_argument("--offline", action="store_true", help="only data/school/about.md")
    a = ap.parse_args()
    if not a.offline and not a.site:
        print("No website: set SCHOOL_SITE_URL or pass --site (or use --offline).")
        return 1
    create_tables()
    kinds = school_site.refresh(a.site, offline=a.offline)
    print(f"{sum(kinds.values())} school fact cards saved: " + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
