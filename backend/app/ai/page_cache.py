"""Saved "AI Explainer" answers for eNote pages.

Thousands of learners read the same eNote pages, so a page is explained once and the answer is
kept (models.PageExplanation). The page's text is read from Tusome itself (read-only, the
integrations.tusome rules), not taken from the browser, so every reader of a page gets the same
answer, and a page whose text changes in Tusome is explained again.

Saved answers are written without anyone's name (generic_system_prompt) and are shared only
between readers who use the same assistant (Akili for learners, Hekima for teachers, ...).
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..integrations.tusome import connect, fetch, html_paragraphs
from ..models import PageExplanation, User, utcnow
from ..prompts import system_prompt

# Change when the whole-page instruction changes, so saved answers are written again.
PROMPT_VERSION = "wholepage-1"

Q_PAGE = """
SELECT p.id, p.topic_id, p.order_number, p.content, t.title, s.name AS subject,
       COALESCE(c.name, t.class_group_name) AS class_level
FROM enote_pages p
JOIN enote_topics t ON t.id = p.topic_id
LEFT JOIN subjects s ON s.id = t.subject_id
LEFT JOIN classes c ON c.id = t.class_id
WHERE p.id = {page_id} AND t.status = 'published' AND t.deleted_at IS NULL
  AND p.deleted_at IS NULL AND p.is_active = 1
"""
Q_ALL_PAGES = """
SELECT p.id, p.topic_id, p.order_number, p.content, t.title, s.name AS subject,
       COALESCE(c.name, t.class_group_name) AS class_level
FROM enote_pages p
JOIN enote_topics t ON t.id = p.topic_id
LEFT JOIN subjects s ON s.id = t.subject_id
LEFT JOIN classes c ON c.id = t.class_id
WHERE t.status = 'published' AND t.deleted_at IS NULL AND p.deleted_at IS NULL AND p.is_active = 1
ORDER BY p.topic_id, p.order_number, p.id
"""

# A page's number within its eNote is its place among the topic's active pages.
Q_PAGE_NUMBER = """
SELECT COUNT(*) AS n FROM enote_pages p
WHERE p.topic_id = {topic_id} AND p.deleted_at IS NULL AND p.is_active = 1
  AND (p.order_number < {order} OR (p.order_number = {order} AND p.id <= {page_id}))
"""


@dataclass
class TusomePage:
    page_id: int
    topic_id: int
    number: int
    title: str
    subject: str | None
    class_level: str | None
    text: str


def page_text(html: str) -> str:
    return "\n".join(html_paragraphs(html or "")).strip()


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", text.lower()))


def same_page(seen: str, stored: str) -> bool:
    """Does the text the reader sent come from this page? Most of the page's words must be in it
    (the browser's copy differs in spacing, list numbers and the like). Stops a reader getting a
    page they cannot open by sending another page's number."""
    page = _words(stored)
    if len(page) < 5:
        return False
    return len(page & _words(seen)) / len(page) >= 0.6


def content_hash(text: str) -> str:
    return hashlib.sha256(f"{PROMPT_VERSION}\n{text}".encode()).hexdigest()


def cache_key(school: str, page_id: int, assistant: str) -> str:
    return f"enote:{school}:{int(page_id)}:{assistant}"


def school_of(user: User) -> str:
    """The Tusome school a signed-in person comes from ("home" for local accounts)."""
    ext = user.external_id or ""
    parts = ext.split(":")
    return parts[1] if len(parts) >= 4 and parts[0] == "tusome" else "home"


def generic_system_prompt(role: str) -> str:
    """The assistant's usual instructions, without the person's name: the answer is shared."""
    return system_prompt(User(role=role, full_name=""))


def _to_page(conn, row: dict) -> TusomePage:
    number = fetch(conn, Q_PAGE_NUMBER.format(topic_id=int(row["topic_id"]), order=int(row["order_number"] or 0),
                                              page_id=int(row["id"])))
    return TusomePage(
        page_id=int(row["id"]), topic_id=int(row["topic_id"]), number=int(number[0]["n"]) if number else 1,
        title=(row["title"] or "").strip(), subject=row["subject"], class_level=row["class_level"],
        text=page_text(row["content"] or ""),
    )


def load_page(url: str, page_id: int) -> TusomePage | None:
    """One published eNote page from Tusome, or None. Blocking (run it in a thread)."""
    conn = connect(url)
    try:
        rows = fetch(conn, Q_PAGE.format(page_id=int(page_id)))
        return _to_page(conn, rows[0]) if rows else None
    finally:
        conn.close()


def all_pages(conn) -> list[TusomePage]:
    return [_to_page(conn, r) for r in fetch(conn, Q_ALL_PAGES)]


def find(db: Session, key: str, h: str) -> PageExplanation | None:
    row = db.scalar(select(PageExplanation).where(PageExplanation.key == key))
    return row if row is not None and row.content_hash == h else None


def save(db: Session, key: str, h: str, answer: str) -> None:
    row = db.scalar(select(PageExplanation).where(PageExplanation.key == key))
    if row is None:
        db.add(PageExplanation(key=key, content_hash=h, answer=answer))
    else:
        row.content_hash, row.answer, row.updated_at = h, answer, utcnow()
    db.commit()


def chunks(text: str, size: int = 24):
    """The saved answer as a stream of small pieces, so it shows and is spoken like a live one."""
    async def gen():
        for i in range(0, len(text), size):
            yield text[i:i + size]
    return gen
