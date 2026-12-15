"""Keeps Tusome AI's school facts in step with the school website's live database.

The website (SCHOOL_SITE_URL, e.g. https://stmark.sc.ug) serves its public pages from its live
database through a read-only public API. Tusome AI reads that API, never the database itself, so it
can only ever see what the website already shows the public: no passwords, private records,
applications or messages. Named high achievers, student essays and exam results are left out too.

What is read:
- /api/public/chatbot-knowledge: fee structures, term programmes, calendar, clubs, programmes, news
  (texts the feed cuts at 1,500 characters are read whole from their own pages);
- /api/public/staff: administrators, heads of department, every subject's teachers, other staff.

The API refreshes the facts by itself every SCHOOL_REFRESH_HOURS (default 6) while it runs;
scripts/import_school_site.py does the same at once."""

import asyncio
import logging
import re
from collections import Counter

import httpx

from ..config import get_settings
from ..db import new_session
from . import school_info

log = logging.getLogger("tusome.school")

HEADERS = {"User-Agent": "TusomeAI school-info import", "Accept": "application/json"}
# Where the whole text of a feed entry lives (the feed cuts long texts at 1,500 characters).
PROGRAMME_PAGES = {"/empowerment/mentorship": "mentorship", "/empowerment/chaplaincy": "chaplaincy",
                   "/empowerment/girl-boy-talk": "girl-boy-talk", "/empowerment/inspiration-night": "inspiration-night",
                   "/empowerment/christmas-cantata": "christmas-cantata", "/explore/student-leadership": "student-leadership",
                   "/academics/co-curricular": "co-curricular"}


def _get(web: httpx.Client, path: str) -> dict:
    r = web.get(path)
    r.raise_for_status()
    return r.json().get("data") or {}


def _first_list(data: dict) -> list[dict]:
    return next((v for v in data.values() if isinstance(v, list)), [])


def _body(item: dict) -> str:
    return item.get("content") or item.get("description") or item.get("message") or ""


def fill_cut_texts(web: httpx.Client, sources: list[dict]) -> None:
    """Swap feed texts that were cut short for the whole text from the page they come from."""
    pages: dict[str, list[dict]] = {}
    for s in sources:
        text, url, kind = s.get("text") or "", s.get("url") or "", s.get("kind")
        if kind in school_info.SKIP_KINDS or len(text) < 1490 or not url.startswith("/"):
            continue
        try:
            if re.match(r"^/(news|clubs|posts)/[^/]+$", url):
                data = _get(web, "/api/public" + url)
                item = next((v for v in data.values() if isinstance(v, dict)), data)
                full = _body(item)
            elif url in PROGRAMME_PAGES:
                if url not in pages:
                    pages[url] = _first_list(_get(web, "/api/public/" + PROGRAMME_PAGES[url]))
                title = (s.get("title") or "").strip()
                item = next((i for i in pages[url] if (i.get("title") or "").strip() == title), None)
                full = _body(item) if item else ""
            else:
                continue
        except (httpx.HTTPError, ValueError):
            continue
        full = school_info.strip_html(full)
        if len(full) > len(text):
            s["text"] = full


def site_cards(site: str) -> list[school_info.Card]:
    """Everything the website shows the public, as fact cards (network calls; may raise)."""
    with httpx.Client(base_url=site.rstrip("/"), timeout=60, headers=HEADERS) as web:
        sources = _get(web, "/api/public/chatbot-knowledge").get("sources") or []
        fill_cut_texts(web, sources)
        groups = _get(web, "/api/public/staff").get("groups") or {}
    return school_info.staff_cards(groups, site) + school_info.feed_cards(sources, site, skip={"staff"} if groups else set())


def refresh(site: str | None = None, offline: bool = False) -> Counter:
    """Rebuilds the school facts: data/school/about.md plus the website. Returns cards per kind."""
    cards = school_info.about_cards()
    if not offline:
        site = site or get_settings().school_site_url
        if not site:
            raise ValueError("No website: set SCHOOL_SITE_URL")
        cards += site_cards(site)
    with new_session() as db:
        school_info.replace_all(db, cards)
    return Counter(c.kind for c in cards)


async def refresh_forever(hours: float, first_after: float = 60) -> None:
    """Background task of the API: refresh now and then. A failed refresh keeps the old facts."""
    await asyncio.sleep(first_after)
    while True:
        try:
            kinds = await asyncio.to_thread(refresh)
            log.info("school facts refreshed from the website: %s cards", sum(kinds.values()))
        except Exception as e:  # noqa: BLE001 - the website being down must not stop the API
            log.warning("school facts not refreshed (kept the old ones): %s", e)
        await asyncio.sleep(hours * 3600)
