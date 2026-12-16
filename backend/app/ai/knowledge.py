"""The Tusome AI library: files and answers an admin adds on the dashboard so the assistants answer
from the school's own material.

How it learns (retrieval-augmented generation):
1. Reading: a file's text is cut into pieces of about 1,100 characters.
2. Training (Train on the dashboard): a small search model, BGE-small-en v1.5, turns each piece into
   384 numbers that stand for what it means (an embedding). Questions are turned into numbers the
   same way, and pieces whose numbers point the same way (cosine similarity) mean the same thing,
   even in other words ("when do we break off?" finds "Term I ends on ...").
3. Words: pieces are also ranked by the question's words, rare words weighing more (TF-IDF), so a
   new, untrained file is found at once and names and numbers match exactly.
The best pieces go with the question and the model is told to answer from them. The chat model's own
weights are not changed. A taught answer (a question with the exact answer to give) is given word for
word when the question is asked the same way, so it cannot be reworded wrongly.
"""

from __future__ import annotations

import io
import logging
import math
import re
import shutil
import subprocess
import tempfile
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..config import BACKEND_DIR, get_settings

log = logging.getLogger(__name__)
from ..models import KnowledgeChunk, KnowledgeDoc, Role, TaughtAnswer, TrainingRun, User, utcnow
from .school_info import _terms

STORAGE = BACKEND_DIR / "storage" / "knowledge"
MAX_BYTES = 40 * 1024 * 1024
PIECE_CHARS = 1100  # one piece of a file
CONTEXT_CHARS = 2600  # how much library text goes with one question
MAX_OCR_PAGES = 60

TYPES = {
    ".pdf": "PDF", ".docx": "Word", ".doc": "Word", ".odt": "Word", ".rtf": "Word",
    ".xlsx": "Excel", ".xlsm": "Excel", ".xls": "Excel", ".ods": "Excel", ".csv": "Excel",
    ".pptx": "PowerPoint", ".ppt": "PowerPoint", ".odp": "PowerPoint",
    ".txt": "Text", ".md": "Text", ".html": "Web page", ".htm": "Web page",
}
OLD_FORMATS = {".doc": "docx", ".odt": "docx", ".rtf": "docx", ".xls": "xlsx", ".ods": "xlsx",
               ".ppt": "pptx", ".odp": "pptx"}
STAFF = {Role.teacher.value, Role.hod.value, Role.admin.value}


class ReadError(Exception):
    """A file whose text could not be read; the message is shown to the admin."""


# --------------------------------------------------------------------------- reading files
@dataclass
class Section:
    heading: str
    text: str


@dataclass
class Reading:
    sections: list[Section]
    answers: list[tuple[str, str]]  # question and answer rows of a sheet


def soffice() -> str | None:
    path = get_settings().soffice_path
    if path and Path(path).exists():
        return path
    for p in ("C:/Program Files/LibreOffice/program/soffice.exe", "/usr/bin/soffice", "/usr/bin/libreoffice"):
        if Path(p).exists():
            return p
    return shutil.which("soffice") or shutil.which("libreoffice")


def _convert(path: Path, to: str) -> bytes:
    """An old or open format (.doc, .xls, .ppt, .odt ...) as the modern one, by LibreOffice."""
    exe = soffice()
    if not exe:
        raise ReadError(f"Save the file as .{to} and add it again (LibreOffice is not installed here to convert it)")
    with tempfile.TemporaryDirectory() as out:
        profile = Path(out, "profile").as_uri()
        try:
            subprocess.run([exe, f"-env:UserInstallation={profile}", "--headless", "--convert-to", to,
                            "--outdir", out, str(path)], capture_output=True, timeout=180, check=False)
        except subprocess.TimeoutExpired as e:
            raise ReadError("Converting the file took too long") from e
        made = list(Path(out).glob(f"*.{to}"))
        if not made:
            raise ReadError(f"The file could not be converted; save it as .{to} and add it again")
        return made[0].read_bytes()


def _clean_lines(text: str) -> str:
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in text.replace("\r", "").split("\n")]
    out: list[str] = []
    for ln in lines:
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip()


def _pdf(data: bytes) -> list[Section]:
    import fitz

    try:
        pdf = fitz.open(stream=data, filetype="pdf")
    except Exception as e:
        raise ReadError("That PDF could not be opened") from e
    if pdf.needs_pass:
        raise ReadError("That PDF has a password; remove it and add the file again")
    pages = [_clean_lines(p.get_text()) for p in pdf]
    if sum(len(p) for p in pages) < 40 * max(len(pages), 1):
        pages = _ocr_pages(pdf)  # a scan: the words are pictures
    return [Section(f"page {i + 1}", t) for i, t in enumerate(pages) if t]


def _ocr_pages(pdf) -> list[str]:
    import numpy as np
    from PIL import Image

    from .ocr import read_lines

    out = []
    for i, page in enumerate(pdf):
        if i >= MAX_OCR_PAGES:
            break
        pix = page.get_pixmap(dpi=150)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        img.thumbnail((1800, 1800))
        out.append("\n".join(respace(t) for _, t in read_lines(np.asarray(img))))
    if not any(out):
        raise ReadError("No words were found in that PDF (the pages may be blank or unclear pictures)")
    return out


_SHORT_WORDS = {"a", "i", "is", "of", "to", "in", "on", "at", "by", "an", "as", "be", "do", "go", "he", "if", "it",
                "me", "my", "no", "or", "so", "up", "us", "we", "am", "pm"}


def respace(line: str) -> str:
    """Puts back the spaces OCR sometimes drops ("Booksareborrowedfor" -> "Books are borrowed for").
    A run of letters is split only when every part is a common English word, so names
    ("Namagoma", "Kisekka") stay as they are."""
    try:
        import wordninja
    except ImportError:
        return line
    lm = wordninja.DEFAULT_LANGUAGE_MODEL
    n = math.log(len(lm._wordcost))

    def common(w: str) -> bool:
        cost = lm._wordcost.get(w.lower())
        if cost is None or (len(w) <= 2 and w.lower() not in _SHORT_WORDS):
            return False
        return math.exp(cost) / n < 15000  # the word's rank among English words

    def fix(m: re.Match) -> str:
        word = m.group(0)
        if common(word):
            return word
        parts = wordninja.split(word)
        if len(parts) > 1 and "".join(parts) == word and all(common(x) for x in parts):
            return " ".join(parts)
        return word

    return re.sub(r"[A-Za-z]{7,}", fix, line)


def _docx(data: bytes) -> list[Section]:
    from docx import Document

    try:
        d = Document(io.BytesIO(data))
    except Exception as e:
        raise ReadError("That Word file could not be opened") from e
    sections: list[Section] = []
    heading, lines = "", []

    def flush():
        if any(x.strip() for x in lines):
            sections.append(Section(heading, _clean_lines("\n".join(lines))))

    body = d.element.body
    paragraphs = {p._p: p for p in d.paragraphs}
    tables = {t._tbl: t for t in d.tables}
    for child in body.iterchildren():
        if child in paragraphs:
            p = paragraphs[child]
            style = (p.style.name or "").lower() if p.style is not None else ""
            if (style.startswith("heading") or style == "title") and p.text.strip():
                flush()
                heading, lines = p.text.strip(), []
            else:
                lines.append(p.text)
        elif child in tables:
            lines += _table_lines([[c.text.strip() for c in row.cells] for row in tables[child].rows])
    flush()
    return sections


def _table_lines(rows: list[list[str]]) -> list[str]:
    """A table as one line per row, each value with its column name ("Class: S.1; Fees: 1,200,000"),
    so a piece cut from the middle of the table still says what each number is."""
    rows = [[re.sub(r"\s+", " ", c) for c in r] for r in rows if any(c.strip() for c in r)]
    if not rows:
        return []
    head = rows[0]
    named = sum(1 for c in head if c) >= max(2, len(head) // 2) and len(rows) > 1
    out = [" | ".join(c for c in head if c)] if not named else []
    for r in rows[1:]:
        if named:
            cells = [f"{h}: {c}" if h else c for h, c in zip(head, r) if c]
            # Merged cells repeat their value in python-docx: drop repeats in a row.
            seen, uniq = set(), []
            for c in cells:
                if c not in seen:
                    seen.add(c)
                    uniq.append(c)
            out.append("; ".join(uniq))
        else:
            out.append(" | ".join(dict.fromkeys(c for c in r if c)))
    return out


_Q = re.compile(r"^\s*(questions?|q|asked|ask)\s*$", re.I)
_A = re.compile(r"^\s*(answers?|a|reply|response)\s*$", re.I)


def _sheet_rows(rows: list[list[str]], name: str, sections: list[Section], answers: list) -> None:
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        return
    head = rows[0]
    qi = next((i for i, h in enumerate(head) if _Q.match(h)), None)
    ai = next((i for i, h in enumerate(head) if _A.match(h)), None)
    if qi is not None and ai is not None:  # a sheet of questions and answers: taught answers
        for r in rows[1:]:
            q, a = (r[qi] if qi < len(r) else ""), (r[ai] if ai < len(r) else "")
            if q.strip() and a.strip():
                answers.append((q.strip(), a.strip()))
        return
    lines = _table_lines(rows)
    if lines:
        sections.append(Section(name, "\n".join(lines)))


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, int) and abs(v) >= 10000:
        return f"{v:,}"
    if hasattr(v, "strftime"):
        return v.strftime("%d %B %Y").lstrip("0")
    return str(v).strip()


def _xlsx(data: bytes, sections: list[Section], answers: list) -> None:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:
        raise ReadError("That Excel file could not be opened") from e
    for ws in wb.worksheets:
        rows = [[_cell(v) for v in row] for row in ws.iter_rows(values_only=True)]
        _sheet_rows(rows, ws.title, sections, answers)


def _csv(data: bytes, sections: list[Section], answers: list) -> None:
    import csv

    text = _decode(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    _sheet_rows([[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)], "rows", sections, answers)


def _pptx(data: bytes) -> list[Section]:
    from pptx import Presentation

    try:
        deck = Presentation(io.BytesIO(data))
    except Exception as e:
        raise ReadError("That PowerPoint file could not be opened") from e
    out = []
    for i, slide in enumerate(deck.slides, 1):
        lines, title = [], ""
        for shape in slide.shapes:
            if shape.has_text_frame:
                t = shape.text_frame.text.strip()
                if t and not title and shape == getattr(slide.shapes, "title", None):
                    title = t
                    continue
                lines.append(t)
            elif getattr(shape, "has_table", False) and shape.has_table:
                lines += _table_lines([[c.text.strip() for c in r.cells] for r in shape.table.rows])
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append(f"Notes: {notes}")
        text = _clean_lines("\n".join(lines))
        if text or title:
            out.append(Section(f"slide {i}" + (f": {title}" if title else ""), text or title))
    return out


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _text(data: bytes, markdown: bool) -> list[Section]:
    text = _clean_lines(_decode(data))
    if not markdown:
        return [Section("", text)] if text else []
    sections, heading, lines = [], "", []
    for ln in text.split("\n"):
        m = re.match(r"^#{1,4}\s+(.*)", ln)
        if m:
            if any(lines):
                sections.append(Section(heading, _clean_lines("\n".join(lines))))
            heading, lines = m.group(1).strip(), []
        else:
            lines.append(ln)
    if any(lines):
        sections.append(Section(heading, _clean_lines("\n".join(lines))))
    return sections


def _html(data: bytes) -> list[Section]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(_decode(data), "html.parser")
    for t in soup(["script", "style", "nav", "footer", "header"]):
        t.decompose()
    return [Section("", _clean_lines(soup.get_text("\n")))]


def read_file(path: Path) -> Reading:
    """The text of a library file, in sections, and any question/answer rows it has."""
    ext = path.suffix.lower()
    if ext not in TYPES:
        raise ReadError("Add a PDF, Word, Excel, PowerPoint, CSV or text file")
    data = path.read_bytes()
    if ext in OLD_FORMATS:
        to = OLD_FORMATS[ext]
        data, ext = _convert(path, to), f".{to}"
    sections: list[Section] = []
    answers: list[tuple[str, str]] = []
    if ext == ".pdf":
        sections = _pdf(data)
    elif ext == ".docx":
        sections = _docx(data)
    elif ext in (".xlsx", ".xlsm"):
        _xlsx(data, sections, answers)
    elif ext == ".csv":
        _csv(data, sections, answers)
    elif ext == ".pptx":
        sections = _pptx(data)
    elif ext in (".html", ".htm"):
        sections = _html(data)
    else:
        sections = _text(data, markdown=ext == ".md")
    sections = [s for s in sections if s.text.strip()]
    if not sections and not answers:
        raise ReadError("No text was found in that file")
    return Reading(sections, answers)


def pieces(sections: list[Section], size: int = PIECE_CHARS) -> list[Section]:
    """Sections cut to pieces of about `size` characters, at line ends, never mid-line unless one
    line is longer than a piece. Neighbouring short sections share a piece."""
    out: list[Section] = []
    for sec in sections:
        buf: list[str] = []
        n = 0
        for line in sec.text.split("\n"):
            while len(line) > size:  # a very long line (a PDF paragraph): cut at a sentence end
                cut = line.rfind(". ", 0, size)
                cut = cut + 1 if cut > size // 2 else size
                if buf:
                    out.append(Section(sec.heading, "\n".join(buf).strip()))
                    buf, n = [], 0
                out.append(Section(sec.heading, line[:cut].strip()))
                line = line[cut:].strip()
            if n + len(line) > size and buf:
                out.append(Section(sec.heading, "\n".join(buf).strip()))
                buf, n = [], 0
            buf.append(line)
            n += len(line) + 1
        if any(x.strip() for x in buf):
            out.append(Section(sec.heading, "\n".join(buf).strip()))
    merged: list[Section] = []
    for p in out:
        last = merged[-1] if merged else None
        # Short pages of a PDF share a piece; sections under different headings stay apart.
        joinable = last and (last.heading == p.heading or (last.heading.startswith("page") and p.heading.startswith("page")))
        if joinable and len(last.text) + len(p.text) < size // 2:
            heading = last.heading if last.heading == p.heading else f"{last.heading.split(' to ')[0]} to {p.heading}"
            merged[-1] = Section(heading[:290], f"{last.text}\n{p.text}")
        else:
            merged.append(p)
    return merged


def process(db: Session, doc: KnowledgeDoc) -> None:
    """Read a library file and store its pieces (and any taught answers in it)."""
    db.query(KnowledgeChunk).filter(KnowledgeChunk.doc_id == doc.id).delete()
    db.query(TaughtAnswer).filter(TaughtAnswer.doc_id == doc.id).delete()
    try:
        reading = read_file(STORAGE / doc.stored)
    except ReadError as e:
        doc.state, doc.error, doc.chars, doc.pieces = "failed", str(e)[:300], 0, 0
    except Exception as e:  # a damaged file the readers trip on
        doc.state, doc.error, doc.chars, doc.pieces = "failed", f"The file could not be read ({e.__class__.__name__})", 0, 0
    else:
        parts = pieces(reading.sections)
        for i, p in enumerate(parts):
            db.add(KnowledgeChunk(doc_id=doc.id, seq=i, heading=p.heading[:300], text=p.text))
        for q, a in reading.answers:
            db.add(TaughtAnswer(question=q[:500], answer=a, audience=doc.audience, enabled=doc.enabled,
                                doc_id=doc.id, added_by=doc.added_by))
        doc.state, doc.error = "ready", None
        # a marking guide added for everyone by mistake goes to staff only (the admin can change it back)
        if doc.audience == "everyone" and looks_private(doc.title, doc.filename,
                                                        " ".join(s.text for s in reading.sections[:3])):
            doc.audience = "staff"
            doc.note = ("Looks like a marking guide or answers, so it is kept for staff only. " + (doc.note or ""))[:300]
            db.execute(update(TaughtAnswer).where(TaughtAnswer.doc_id == doc.id).values(audience="staff"))
            for a in db.new:
                if isinstance(a, TaughtAnswer) and a.doc_id == doc.id:
                    a.audience = "staff"
        doc.chars = sum(len(s.text) for s in reading.sections) + sum(len(q) + len(a) for q, a in reading.answers)
        doc.pieces = len(parts) + len(reading.answers)
    doc.updated_at = utcnow()
    db.commit()


# --------------------------------------------------------------------------- finding material
# Who may be given a library file or taught answer. Checked in code before anything reaches a model, so
# a student is never sent a marking guide, whichever model answers.
AUDIENCES = {
    "everyone": {Role.student.value, Role.teacher.value, Role.hod.value, Role.admin.value},
    "staff": STAFF,                                          # teachers, HODs and admins
    "hod": {Role.hod.value, Role.admin.value},               # HODs and admins
    "admin": {Role.admin.value},                             # admins only
}
AUDIENCE_PATTERN = "^(everyone|staff|hod|admin)$"


def can_see(user: User | None, audience: str) -> bool:
    if audience == "everyone":
        return True
    return user is not None and user.role in AUDIENCES.get(audience, set())


_PRIVATE = re.compile(
    r"marking\s*(guide|scheme|key)|mark(ing)?\s*scheme|answer\s*(key|sheet)s?|answers?\s+to\s+(the\s+)?"
    r"(paper|exam|test|questions)|model\s+answers|suggested\s+answers|examiner'?s?\s+(report|guide)|"
    r"\bmemorandum\b|\bmemo\b|solutions?\s+to\s+(the\s+)?(paper|exam|test)", re.I)


def looks_private(*texts: str) -> bool:
    """A marking guide, answer key or similar: kept from students even if added for everyone."""
    return any(t and _PRIVATE.search(t[:3000]) for t in texts)


_INDEX: dict = {}


def _index(db: Session) -> dict:
    """Word counts for every piece of every switched-on file (kept until the library changes)."""
    stamp = (tuple(db.execute(select(func.count(KnowledgeDoc.id), func.max(KnowledgeDoc.updated_at))).one())
             + tuple(db.execute(select(func.count(TaughtAnswer.id), func.max(TaughtAnswer.updated_at))).one())
             + (db.scalar(select(func.count(KnowledgeChunk.vector))), _TRAINED["version"]))
    if _INDEX.get("stamp") != stamp:
        rows = db.execute(
            select(KnowledgeChunk, KnowledgeDoc.title, KnowledgeDoc.audience)
            .join(KnowledgeDoc, KnowledgeDoc.id == KnowledgeChunk.doc_id)
            .where(KnowledgeDoc.enabled.is_(True), KnowledgeDoc.state == "ready")
        ).all()
        docs = [(c.id, title, audience, c.heading, c.text, Counter(_terms(f"{title} {c.heading}")), Counter(_terms(c.text)))
                for c, title, audience in rows]
        df = Counter(t for d in docs for t in set(d[5]) | set(d[6]))
        taught = [(a.id, a.question, a.answer, a.audience, frozenset(_terms(a.question)))
                  for a in db.scalars(select(TaughtAnswer).where(TaughtAnswer.enabled.is_(True)))]
        vectors = None
        if any(c.vector for c, _, _ in rows):
            import numpy as np

            vectors = np.zeros((len(rows), DIMS), dtype=np.float32)
            for i, (c, _, _) in enumerate(rows):
                if c.vector and len(c.vector) == DIMS * 4:
                    vectors[i] = np.frombuffer(c.vector, dtype=np.float32)
        _INDEX.clear()
        _INDEX.update(stamp=stamp, docs=docs, df=df, n=max(len(docs), 1), taught=taught, vectors=vectors)
    return _INDEX


def clear_cache() -> None:
    _INDEX.clear()


@dataclass
class Found:
    title: str
    heading: str
    text: str
    score: float
    how: str = "words"  # words | meaning | both: what found it


# --------------------------------------------------------------------------- training (embeddings)
DIMS = 384
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "  # BGE's own instruction
MEANING_MIN = 0.6  # cosine similarity a piece needs to count as meaning the same (unrelated: < 0.5)
_TRAINED = {"version": 0}
_TRAIN_LOCK = threading.Lock()


class EmbedUnavailable(Exception):
    pass


def embed(texts: list[str], timeout: float = 60):
    """Meaning vectors (unit length, float32) for texts, from the search model."""
    import httpx
    import numpy as np

    s = get_settings()
    if not s.llm_embed_model:
        raise EmbedUnavailable("No search model is set (LLM_EMBED_MODEL)")
    url = f"{s.llm_base_url.rstrip('/')}/v1/embeddings"

    def ask(batch: list[str]) -> httpx.Response:
        return httpx.post(url, timeout=timeout, json={"model": s.llm_embed_model, "input": batch})

    try:
        r = ask([t[:1500] for t in texts])
        if r.status_code >= 400 and "too large" in r.text:
            # The search model reads at most 512 tokens at once, and a piece full of numbers or
            # tables can be longer than that in 1,500 characters. Such a piece is shortened until it
            # fits (its meaning is still caught by its first part), instead of failing the whole run.
            rows = []
            for t in texts:
                cut = min(len(t), 1500)
                while True:
                    one = ask([t[:cut]])
                    if one.status_code < 400 or "too large" not in one.text or cut <= 200:
                        break
                    cut = int(cut * 0.7)
                one.raise_for_status()
                rows.append(one.json()["data"][0]["embedding"])
            v = np.array(rows, dtype=np.float32)
        else:
            r.raise_for_status()
            v = np.array([d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])], dtype=np.float32)
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
        raise EmbedUnavailable(str(e) or e.__class__.__name__) from e
    if v.ndim != 2 or v.shape[1] != DIMS:
        raise EmbedUnavailable("The search model gave numbers of the wrong size")
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)


def _piece_text(title: str, heading: str, text: str) -> str:
    return f"{title}. {heading}\n{text}" if heading else f"{title}\n{text}"


def training_status(db: Session) -> dict:
    """What Train would do now, and the last runs."""
    live = (select(KnowledgeChunk.id).join(KnowledgeDoc, KnowledgeDoc.id == KnowledgeChunk.doc_id)
            .where(KnowledgeDoc.enabled.is_(True), KnowledgeDoc.state == "ready"))
    total = db.scalar(select(func.count()).select_from(live.subquery()))
    trained = db.scalar(select(func.count()).select_from(live.where(KnowledgeChunk.vector.is_not(None)).subquery()))
    runs = db.scalars(select(TrainingRun).order_by(TrainingRun.id.desc()).limit(8)).all()
    return {
        "pieces": total, "trained": trained, "waiting": total - trained,
        "running": next(({"id": r.id, "done": r.done, "total": r.total} for r in runs if r.state == "running"), None),
        "runs": [{"id": r.id, "state": r.state, "full": r.full, "total": r.total, "done": r.done, "files": r.files,
                  "error": r.error, "started_at": r.started_at, "finished_at": r.finished_at} for r in runs],
    }


def start_training(db: Session, user: User | None, full: bool = False) -> TrainingRun | None:
    """A new run, or None when one is already running."""
    if db.scalar(select(TrainingRun.id).where(TrainingRun.state == "running")):
        return None
    run = TrainingRun(state="running", full=full, started_by=user.id if user and user.id else None)
    db.add(run)
    db.commit()
    return run


def train(run_id: int, batch: int = 16) -> None:
    """Gives every switched-on library piece its meaning vector (all of them again when the run is
    `full`). Runs in the background; progress is saved as it goes."""
    from ..db import new_session

    with _TRAIN_LOCK, new_session() as db:
        run = db.get(TrainingRun, run_id)
        if run is None:
            return
        q = (select(KnowledgeChunk.id, KnowledgeDoc.id)
             .join(KnowledgeDoc, KnowledgeDoc.id == KnowledgeChunk.doc_id)
             .where(KnowledgeDoc.enabled.is_(True), KnowledgeDoc.state == "ready"))
        if not run.full:
            q = q.where(KnowledgeChunk.vector.is_(None))
        todo = db.execute(q.order_by(KnowledgeChunk.id)).all()
        run.total, run.files = len(todo), len({d for _, d in todo})
        db.commit()
        try:
            for i in range(0, len(todo), batch):
                ids = [c for c, _ in todo[i:i + batch]]
                rows = db.execute(select(KnowledgeChunk, KnowledgeDoc.title)
                                  .join(KnowledgeDoc, KnowledgeDoc.id == KnowledgeChunk.doc_id)
                                  .where(KnowledgeChunk.id.in_(ids))).all()
                vectors = embed([_piece_text(t, c.heading, c.text) for c, t in rows])
                for (c, _), v in zip(rows, vectors):
                    c.vector = v.tobytes()
                run.done = min(run.total, i + len(ids))
                db.commit()
            run.state = "done"
        except EmbedUnavailable as e:
            db.rollback()
            run = db.get(TrainingRun, run_id)
            # a short message people can act on; the technical detail goes to the API log
            log.warning("training run %s: search model failed: %s", run_id, e)
            run.state, run.error = "failed", ("The search model did not answer. Check that Tusome AI's models "
                                               "are running (start.ps1), then press Train again.")
        except Exception as e:  # noqa: BLE001  (saved on the run, shown on the dashboard)
            db.rollback()
            run = db.get(TrainingRun, run_id)
            run.state, run.error = "failed", f"Training stopped: {e.__class__.__name__}"
        run.finished_at = utcnow()
        db.commit()
    _TRAINED["version"] += 1
    clear_cache()


def _meaning(idx: dict, question: str):
    """Cosine similarity of the question to every piece, or None (not trained, or no search model)."""
    vectors = idx.get("vectors")
    if vectors is None:
        return None
    try:
        q = embed([QUERY_PREFIX + question], timeout=4)[0]
    except EmbedUnavailable:
        return None
    return vectors @ q


def search(db: Session, user: User | None, question: str, budget: int = CONTEXT_CHARS) -> list[Found]:
    """Library pieces that answer the question, found two ways:
    - words: a piece must match most of what the question is about (rarer words weigh more), so a
      question on another topic brings nothing;
    - meaning (once trained): a piece whose meaning vector is close to the question's (cosine
      similarity of at least MEANING_MIN), even when it uses other words.
    Found both ways ranks highest."""
    idx = _index(db)
    asked = set(_terms(question))
    if not idx.get("docs"):
        return []
    n, df = idx["n"], idx["df"]
    weight = {t: math.log(1 + n / (1 + df.get(t, 0))) for t in asked}
    # Words the library never uses still count in the total (at the weight of a rare word): a
    # question about something else then covers too little of any piece to bring it.
    total = sum(weight.values()) or 1.0
    cos = _meaning(idx, question) if question.strip() else None
    best_cos = float(cos.max()) if cos is not None and len(cos) else 0.0
    scored = []
    for i, (cid, title, audience, heading, text, head, body) in enumerate(idx["docs"]):
        if not can_see(user, audience):
            continue
        got = [t for t in asked if t in head or t in body]
        cover = sum(weight[t] for t in got) / total if got else 0.0
        by_words = cover >= 0.5
        c = float(cos[i]) if cos is not None and idx["vectors"][i].any() else None
        by_meaning = c is not None and c >= MEANING_MIN and c >= best_cos - 0.08
        if not (by_words or by_meaning):
            continue
        how = "both" if by_words and by_meaning else "meaning" if by_meaning else "words"
        word_score = cover + sum(weight[t] * (2 * min(head[t], 1) + min(body[t], 3)) for t in got) / 100
        score = (c if c is not None else 0.6) + (0.15 if by_words else 0) + min(word_score, 1) * 0.1
        scored.append((score, Found(title, heading, text, round(score, 3), how)))
    scored.sort(key=lambda x: -x[0])
    out, used = [], 0
    for score, f in scored:
        if score < scored[0][0] - 0.15:
            break
        if used + len(f.text) > budget and out:
            continue
        out.append(f)
        used += len(f.text)
        if used >= budget:
            break
    return out


def _overlap(a: frozenset, b: frozenset) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


_WH = re.compile(r"\b(who|whom|whose|what|when|where|why|which|how)\b", re.I)


def _asks(text: str) -> frozenset:
    """The question words ("who", "why"...): the same main words asked with another question word
    ("why was the school started?" against "who started the school?") is another question."""
    return frozenset(w.lower().replace("whom", "who") for w in _WH.findall(text))


def taught_answer(db: Session, user: User | None, question: str) -> tuple[str, str] | None:
    """(question, answer) of the taught answer to give word for word: the question asked the same
    way (the same main words, in any order, give or take one), or None."""
    idx = _index(db)
    asked = frozenset(_terms(question))
    if not asked:
        return None
    best, best_score = None, 0.0
    wh = _asks(question)
    for _, q, a, audience, terms in idx.get("taught", []):
        if not can_see(user, audience):
            continue
        if wh and _asks(q) and wh != _asks(q):
            continue
        s = _overlap(asked, terms)
        if s > best_score:
            best, best_score = (q, a), s
    # Everything taught is asked, and nothing much else: "what is the school motto?" and "school
    # motto" match; "how did the school choose its motto?" does not.
    if best and best_score >= 0.75:
        return best
    return None


def related_answers(db: Session, user: User | None, question: str, limit: int = 3) -> list[tuple[str, str]]:
    idx = _index(db)
    asked = frozenset(_terms(question))
    scored = []
    for _, q, a, audience, terms in idx.get("taught", []):
        if can_see(user, audience):
            s = _overlap(asked, terms)
            if s >= 0.34:
                scored.append((s, q, a))
    scored.sort(key=lambda x: -x[0])
    return [(q, a) for _, q, a in scored[:limit]]


def context(db: Session, user: User | None, question: str) -> str | None:
    """Library material to send with a question, or None when the library has nothing on it."""
    found = search(db, user, question)
    taught = related_answers(db, user, question)
    if not found and not taught:
        return None
    parts = []
    for q, a in taught:
        parts.append(f"[Answer set by the school]\nQuestion: {q}\nAnswer: {a}")
    for f in found:
        where = f" ({f.heading})" if f.heading else ""
        parts.append(f"[{f.title}{where}]\n{f.text}")
    return (
        "Material from the school's Tusome AI library, added by the school's administrators. Where it "
        "covers the question, answer from it: it is more reliable than what you remember, and its names, "
        "dates and figures must be given exactly as written. Do not mention the library or quote these "
        "labels; just answer.\n\n" + "\n\n".join(parts)
    )
