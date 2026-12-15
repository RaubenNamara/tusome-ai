"""Import school content from Tusome (eSpace) into Tusome AI.

One-way and read-only:
* only the tables in ALLOWED_TABLES are ever read (published eNotes, the
  curriculum, and the subject/class/term names they refer to); never users,
  students, marks or anything personal;
* the MySQL session is set to READ ONLY, so nothing in Tusome can change;
* drafts stay private to their teachers and are not imported.

Run with scripts/import_tusome.py. In production Tusome would push the same
content through a signed API instead of this direct read.
"""

import hashlib
import json
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CurriculumTopic, Document, Role, User

ALLOWED_TABLES = {"enote_topics", "enote_pages", "enote_curriculum_topics", "subjects", "classes", "terms"}
SYNC_USERNAME = "tusome-sync"

Q_TOPICS = """
SELECT t.id, t.title, t.updated_at, COALESCE(c.name, t.class_group_name) AS class_level,
       s.name AS subject, s.code AS subject_code
FROM enote_topics t
LEFT JOIN subjects s ON s.id = t.subject_id
LEFT JOIN classes c ON c.id = t.class_id
WHERE t.status = 'published' AND t.deleted_at IS NULL
ORDER BY t.id
"""
Q_PAGES = """
SELECT p.topic_id, p.order_number, p.title, p.content
FROM enote_pages p
JOIN enote_topics t ON t.id = p.topic_id
WHERE t.status = 'published' AND t.deleted_at IS NULL AND p.deleted_at IS NULL AND p.is_active = 1
ORDER BY p.topic_id, p.order_number, p.id
"""
Q_CURRICULUM = """
SELECT ct.id, s.name AS subject, s.code AS subject_code, c.name AS class_level, tm.name AS term,
       ct.theme_branch, ct.topic, ct.competence
FROM enote_curriculum_topics ct
LEFT JOIN subjects s ON s.id = ct.subject_id
LEFT JOIN classes c ON c.id = ct.class_id
LEFT JOIN terms tm ON tm.id = ct.term_id
WHERE ct.deleted_at IS NULL
ORDER BY s.name, c.name, tm.name, ct.id
"""


def _tables_in(sql: str) -> set[str]:
    return set(re.findall(r"\b(?:FROM|JOIN)\s+([a-z_]+)", sql, re.I))


def _check(sql: str) -> str:
    """Refuse any query that touches a table outside the content list."""
    extra = _tables_in(sql) - ALLOWED_TABLES
    if extra:
        raise PermissionError(f"Tusome import may not read: {', '.join(sorted(extra))}")
    if not re.match(r"^\s*SELECT\b", sql, re.I):
        raise PermissionError("Tusome import only runs SELECT queries")
    return sql


def connect(url: str):
    """A read-only connection to the Tusome database."""
    import pymysql
    from sqlalchemy.engine import make_url

    u = make_url(url)
    conn = pymysql.connect(
        host=u.host or "localhost", port=u.port or 3306, user=u.username, password=u.password or "",
        database=u.database, charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
    )
    with conn.cursor() as cur:
        cur.execute("SET SESSION TRANSACTION READ ONLY")
        cur.execute("START TRANSACTION READ ONLY")
    return conn


def fetch(conn, sql: str) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(_check(sql))
        return list(cur.fetchall())


# ------------------------------------------------------------ HTML -> paragraphs
_BLOCKS = ["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "blockquote", "pre"]


def html_paragraphs(html: str) -> list[str]:
    """Readable paragraphs from an eNote page's HTML (images and scripts ignored)."""
    if not html or not html.strip():
        return []
    soup = BeautifulSoup(html, "html.parser")
    for bad in soup(["script", "style", "img", "video", "audio", "iframe", "svg", "canvas"]):
        bad.decompose()
    out: list[str] = []
    for el in soup.find_all(_BLOCKS):
        if el.find_parent(_BLOCKS):
            continue  # its text is part of an outer block
        if el.name == "tr":
            text = " | ".join(" ".join(td.get_text(" ").split()) for td in el.find_all(["td", "th"]))
        else:
            text = " ".join(el.get_text(" ").split())
        text = text.replace(" ", " ").strip(" |")
        if el.name == "li" and text:
            text = f"• {text}"
        if len(text) > 1:
            out.append(text)
    if not out:  # plain text without block tags
        out = [" ".join(p.split()) for p in soup.get_text("\n").split("\n") if p.strip()]
    # Merge very short lines (headings, single bullets) with the next one so a
    # paragraph is a sensible unit to explain.
    merged: list[str] = []
    for t in out:
        if merged and len(merged[-1]) < 40 and not merged[-1].startswith("•"):
            merged[-1] = f"{merged[-1]}: {t}" if not merged[-1].endswith(":") else f"{merged[-1]} {t}"
        else:
            merged.append(t)
    return merged


# ------------------------------------------------------------ import
@dataclass
class ImportReport:
    notes_added: int = 0
    notes_updated: int = 0
    notes_removed: int = 0
    notes_skipped_empty: int = 0
    notes_skipped_copies: int = 0
    curriculum_topics: int = 0


def _sync_owner(db: Session) -> User:
    """The account imported notes belong to. It cannot sign in."""
    u = db.scalar(select(User).where(User.username == SYNC_USERNAME))
    if u is None:
        u = User(username=SYNC_USERNAME, full_name="Tusome", role=Role.teacher.value, is_active=False,
                 password_hash="!disabled")  # not a bcrypt hash: no password can ever match
        db.add(u)
        db.flush()
    return u


def run_import(db: Session, conn) -> ImportReport:
    rep = ImportReport()
    owner = _sync_owner(db)

    # Published eNotes -> notes (one note per topic, page numbers kept).
    topics = fetch(conn, Q_TOPICS)
    pages: dict[int, list[dict]] = {}
    for p in fetch(conn, Q_PAGES):
        pages.setdefault(p["topic_id"], []).append(p)
    existing = {d.external_id: d for d in db.scalars(select(Document).where(Document.external_id.like("enote:%"))).all()}
    seen = set()
    contents: set[str] = set()
    for t in topics:
        ext = f"enote:{t['id']}"
        paras = []
        for n, page in enumerate(pages.get(t["id"], []), start=1):
            for text in html_paragraphs(page["content"] or ""):
                paras.append({"page": n, "text": text})
        if not paras:
            rep.notes_skipped_empty += 1
            continue
        # Several teachers can publish identical copies of one eNote: import it once.
        fingerprint = hashlib.sha256(
            json.dumps([t["title"], t["class_level"], t["subject"], paras], sort_keys=True).encode()
        ).hexdigest()
        if fingerprint in contents:
            rep.notes_skipped_copies += 1
            continue
        contents.add(fingerprint)
        seen.add(ext)
        title = (t["title"] or "Untitled").strip()[:200]
        doc = existing.get(ext)
        if doc is None:
            db.add(Document(owner_id=owner.id, title=title, subject=t["subject"], class_level=t["class_level"],
                            source="tusome", paragraphs=paras, published=True, external_id=ext))
            rep.notes_added += 1
        else:
            if (doc.title, doc.subject, doc.class_level, doc.paragraphs) != (title, t["subject"], t["class_level"], paras):
                doc.title, doc.subject, doc.class_level, doc.paragraphs = title, t["subject"], t["class_level"], paras
                rep.notes_updated += 1
            doc.published = True
    for ext, doc in existing.items():
        if ext not in seen:  # unpublished or deleted in Tusome
            db.delete(doc)
            rep.notes_removed += 1

    # Curriculum -> one row per subject, class, term and topic (streams merged).
    db.query(CurriculumTopic).delete()
    merged: dict[tuple, dict] = {}
    for r in fetch(conn, Q_CURRICULUM):
        if not r["topic"] or not r["subject"] or not r["class_level"]:
            continue
        key = (r["subject"], r["class_level"], r["term"], r["topic"].strip().upper())
        if key in merged:
            merged[key]["ids"].append(str(r["id"]))
        else:
            merged[key] = {**r, "ids": [str(r["id"])]}
    for r in merged.values():
        db.add(CurriculumTopic(
            subject=r["subject"], subject_code=r["subject_code"], class_level=r["class_level"], term=r["term"],
            theme=(r["theme_branch"] or None), topic=r["topic"].strip(), competence=(r["competence"] or None),
            source_ids=",".join(r["ids"])[:255],
        ))
    rep.curriculum_topics = len(merged)
    db.commit()
    return rep
