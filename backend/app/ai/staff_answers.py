"""Questions about the school's staff, answered in code from the website's staff page.

"Who teaches physics?", "who is the HOD of maths?", "who is the PRO?", "what does Kisekka James
teach?", "list the administrators": the answer is built here from the staff page itself (saved by
the school-site refresh), so every name, subject and role is exactly as the website has it. The
model never writes these answers, so it cannot drop, mix up or invent a name. Anything this does not
recognise goes to the model as before, with the matching fact cards.

The staff page is public, so these answers are the same for every role. Students, learners and
Tusome accounts are never part of it."""

import difflib
import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import SchoolFact
from . import school_info

SOURCE = ""  # no "From the school's staff page" line under each answer (asked 2026-12-16)

# Every way a subject is written in a question.
SUBJECT_WORDS = {
    "Physics": r"physics|phy|phys",
    "Chemistry": r"chemistry|chem",
    "Biology": r"biology|bio",
    "Mathematics": r"mathematics|maths?|mtc|sub[\s-]?math\w*",
    "English": r"english|eng",
    "Literature": r"literature|lit",
    "Geography": r"geography|geog?",
    "History": r"history|hist",
    "ICT": r"ict|computer( studies)?|computing",
    "Kiswahili": r"kiswahili|swahili",
    "Luganda": r"luganda",
    "French": r"french",
    "Art": r"fine art|art",
    "Music": r"music",
    "Agriculture": r"agriculture|agric",
    "Entrepreneurship": r"entrepreneurship|ent",
    "Economics": r"economics|econ",
    "CRE": r"cre|christian religious education|divinity",
    "IRE": r"ire|islamic religious education|islam",
    "General Paper": r"general paper|gp",
    "Physical Education": r"physical education|p\.?\s?e|sports",
}
_SUBJECT_RE = {s: re.compile(rf"\b({w})\b", re.I) for s, w in SUBJECT_WORDS.items()}
# Misspelt subject names ("phyiscs", "chemestry", "geograpy") are read as the nearest of these.
_SPELL = {"physics": "Physics", "chemistry": "Chemistry", "biology": "Biology", "mathematics": "Mathematics",
          "english": "English", "literature": "Literature", "geography": "Geography", "history": "History",
          "kiswahili": "Kiswahili", "luganda": "Luganda", "french": "French", "agriculture": "Agriculture",
          "entrepreneurship": "Entrepreneurship", "economics": "Economics"}

# Questions this must leave alone: private records and Tusome's own figures.
_PRIVATE = re.compile(r"\b(students?|learners?|pupils?|users?|accounts?|registered|tusome|sign[- ]?ins?|log[- ]?ins?|"
                      r"passwords?|marks?|scores?|results?|salar\w*|phone|contacts?|numbers? of|email)\b", re.I)
# A question about a subject itself, not about who teaches it ("explain physics", "what is history").
_LESSON = re.compile(r"^\W*(explain|solve|calculate|define|describe|write|prove|summari[sz]e|what is|what are|how (do|does|to))\b", re.I)
_STAFF_WORD = re.compile(r"\b(teach\w*|tutors?|staff|department|dept|hods?|head of|heads? of|heads)\b", re.I)
_HEAD = re.compile(r"\b(hods?|head of( the)?|heads?|leads?|in charge)\b", re.I)
_TEACHERS = re.compile(r"\b(teachers|teach\w*|tutors?|staff|members?|list|all|who are|names)\b", re.I)
_COUNT = re.compile(r"\bhow many\b", re.I)

# Titles asked for by name ("who is the PRO?"), matched against the staff page's own wording.
ROLE_ASKS = [
    (r"\bpro\b|public relations", r"public relations"),
    (r"\b(asst\.?|assistant) (dos|director of studies)\b.{0,15}\b(a|o)[\s-]?level", None),
    (r"\b(dos|director of studies)\b.{0,15}\b(a|o)[\s-]?level|\b(a|o)[\s-]?level (dos|director of studies)", None),
    (r"\b(asst\.?|assistant) (dos|directors? of studies)\b", r"assistant director of studies"),
    (r"\b(dos|directors? of studies)\b", r"^director of studies"),
    (r"deputy.{0,45}(admin|administration)", r"deputy head teacher \(administration"),
    (r"deputy.{0,45}(academic|academics)", r"deputy head teacher \(academics"),
    (r"\bdeput(y|ies)\b", r"deputy head teacher"),
    (r"head\s?(teacher|master|mistress)|\bprincipal\b", r"^head teacher"),
    (r"\bbursar\b", r"bursar"),
    (r"\bchaplain\b", r"chaplain"),
    (r"exams? master|examinations? master", r"exams master"),
    (r"staff ?room master", r"staff room master"),
    (r"librar(ian|ians|y)", r"librarian"),
    (r"\bmatrons?\b", r"matron"),
    (r"\bwardens?\b", r"warden"),
    (r"\bsecurity|guards?\b", r"security"),
    (r"\bcashiers?\b", r"cashier"),
    (r"\baccountants?\b", r"accountant"),
    (r"\bdrivers?\b", r"driver"),
    (r"\bcooks?\b|kitchen", r"kitchen"),
    (r"\bcompound\b", r"compound"),
    (r"\bcustodians?\b", r"custodian"),
    (r"lab(oratory)? technicians?|ict technicians?", r"lab technician"),
    (r"network engineer", r"network engineer"),
    (r"systems? (developer|architect)", r"system"),
    (r"data entr(ant|y)", r"data entrant"),
    (r"\bhr\b|human resource", r"hr secretary"),
    (r"exam(ination)?s? secretary", r"examination secretary"),
    (r"cyber manager", r"cyber manager"),
    (r"procurement", r"procurement"),
]
_ROLE_RE = [(re.compile(q, re.I), w) for q, w in ROLE_ASKS]


def load(db: Session) -> dict | None:
    row = db.scalar(select(SchoolFact).where(SchoolFact.kind == school_info.STAFF_DATA))
    try:
        return json.loads(row.text) if row else None
    except ValueError:
        return None


def _school() -> str:
    name = get_settings().school_name.strip()
    return "St. Mark's College Namagoma" if not name or name.isupper() else name


def subjects_in(text: str) -> list[str]:
    found = [s for s, rx in _SUBJECT_RE.items() if rx.search(text)]
    if found:
        return found
    for w in re.findall(r"[a-z]{5,}", text.lower()):
        near = difflib.get_close_matches(w, list(_SPELL), n=1, cutoff=0.8)
        if near:
            found.append(_SPELL[near[0]])
    return list(dict.fromkeys(found))


def _people(data: dict) -> list[tuple[str, str]]:
    """(name, what they do) for everyone on the staff page."""
    out = []
    for a in data["admin"]:
        out.append((a["name"], f"the {a['role']}"))
    for h in data["hods"]:
        out.append((h["name"], f"the head of the {h['subject']} department (HOD {h['subject']})" if h["subject"]
                    else (f"the {h['dept']}" if h["dept"].lower().endswith("master") else f"the head of {h['dept'].lower()}")))
    for t in data["teachers"]:
        extra = f", and is also a {' and '.join(t['extra'])}" if t["extra"] else ""
        out.append((t["name"], f"a {t['subject']} teacher{extra}"))
    for o in data["office"] + data["support"]:
        out.append((o["name"], f"a member of the non-teaching staff ({o['role']})"))
    return out


# Parts of staff names that are also everyday English words: never enough alone to name someone.
_COMMON = {"were", "rose", "grace", "olive", "pardon", "frank", "bright", "valence", "noah", "maria", "faith", "hope",
           "joy", "will", "may", "mark", "gerald", "sandra", "victoria"}


def _named(data: dict, text: str) -> list[tuple[str, str]]:
    """Staff the question names: two parts of a name, or one part that only one person has."""
    words = set(re.findall(r"[a-z]{3,}", text.lower()))
    people = _people(data)
    score = {n: len(set(re.findall(r"[a-z]{3,}", n.lower())) & words) for n, _ in people}
    best = max(score.values(), default=0)
    if best >= 2:  # "Batindira George William" is him, not every George William
        return [(n, w) for n, w in people if score[n] == best]
    counts: dict[str, int] = {}
    for n, _ in people:
        for part in set(re.findall(r"[a-z]{4,}", n.lower())):
            counts[part] = counts.get(part, 0) + 1
    unique = {p for p, c in counts.items() if c == 1} & words - _COMMON
    if not unique or not re.search(r"\b(who is|who's|what does|which subject|teach|role|job|position|mr|mrs|ms|madam|sir|tr)\b", text, re.I):
        return []
    return [(n, w) for n, w in people if unique & set(re.findall(r"[a-z]{4,}", n.lower()))]


def _teachers_of(data: dict, subject: str) -> tuple[str | None, list[str]]:
    head = next((h["name"] for h in data["hods"] if h["subject"] == subject), None)
    names = [t["name"] + (f" (also a {' and '.join(t['extra'])})" if t["extra"] else "")
             for t in data["teachers"] if t["subject"] == subject]
    return head, names


def _subject_answer(data: dict, subject: str, only_head: bool, count: bool) -> str:
    school = _school()
    head, names = _teachers_of(data, subject)
    if only_head:
        return (f"The head of the {subject} department (HOD {subject}) at {school} is **{head}**." if head else
                f"The school's staff page does not list a head of the {subject} department.")
    if not head and not names:
        return f"The school's staff page does not list any {subject} teachers."
    total = len(names) + bool(head)
    lines = ([f"- {head} (head of department, HOD {subject})"] if head else []) + [f"- {n}" for n in names]
    lead = (f"{school} has **{total}** {subject} teacher{'s' if total != 1 else ''}:" if count else
            f"The {subject} teachers at {school} are:")
    tail = "" if head else f"\n\nThe staff page does not list a head of the {subject} department."
    return lead + "\n" + "\n".join(lines) + tail


def _role_answer(data: dict, text: str) -> str | None:
    school = _school()
    level = re.search(r"\b([ao])[\s-]?level\b", text, re.I)
    for rx, want in _ROLE_RE:
        if not rx.search(text):
            continue
        if want is None:  # DOS / assistant DOS for one level
            assistant = bool(re.search(r"\b(asst\.?|assistant)\b", text, re.I))
            lvl = level.group(1).upper() + "-Level" if level else ""
            want = (r"^assistant director of studies.*" if assistant else r"^director of studies.*") + re.escape(lvl.lower())
        everyone = ([(a["name"], a["role"]) for a in data["admin"]]
                    + [(h["name"], h["dept"] if h["subject"] is None else "") for h in data["hods"]]
                    + [(o["name"], o["role"]) for o in data["office"] + data["support"]]
                    + [(t["name"], " ".join(t["extra"])) for t in data["teachers"] if t["extra"]])
        hits = [(n, r) for n, r in everyone if r and re.search(want, r, re.I)]
        if not hits:
            return None
        if len(hits) == 1:
            n, r = hits[0]
            return f"The {r} at {school} is **{n}**." if not r.islower() else f"**{n}** is the {r} at {school}."
        return f"These are the staff at {school} in that role:\n" + "\n".join(f"- {n} ({r})" for n, r in hits)
    return None


# "Who owns the school?", "who are the directors?", "the proprietor": the school's directors, from the
# website's Board Members page. "Director of studies" (the DOS) is a staff post, answered further down.
_OWNERS = re.compile(r"\bwho\s+(owns?|owens?)\b|\bown(er|ers|ership)\b|\bproprietors?\b|\bdirectors?\b", re.I)
_NOT_OWNERS = re.compile(r"\bdos\b|\bstud(y|ies)\b|\bmusic\b|\bsports?\b|\bgames\b", re.I)


def _directors(db: Session) -> list[str]:
    rows = db.scalars(select(SchoolFact).where(SchoolFact.kind == "board")).all()
    return [r.title for r in rows if re.search(r":\s*Director\b", r.text)]


def _owners_answer(db: Session, text: str) -> str | None:
    if not _OWNERS.search(text) or _NOT_OWNERS.search(text):
        return None
    names = _directors(db)
    if not names:
        return None
    school = _school()
    rows = "\n".join(f"- **{n}** (Director)" for n in names)
    if re.search(r"\bow(n|en)|proprietor", text, re.I):
        return f"{school} is owned by its directors:\n{rows}"
    return f"The directors of {school} are:\n{rows}"


def _list(title: str, rows: list[str]) -> str:
    return f"{title}\n" + "\n".join(f"- {r}" for r in rows)


def answer(db: Session, question: str, previous: list[str] | None = None) -> str | None:
    """The answer to a question about who works at the school, or None to let the model answer."""
    if re.search(r"(?i)\b(my name is|i am|i'm|call me|this is)\s+[a-z]", question):
        return None  # someone saying who they are is not asking about that person
    text = question.strip()
    # The school's own name is not a question about learners' marks.
    plain = re.sub(r"\bst\.?\s*mark'?s\b", "the school", text, flags=re.I)
    if not text or _PRIVATE.search(plain) or (_LESSON.match(text) and not _STAFF_WORD.search(text)):
        return None
    owners = _owners_answer(db, text)
    if owners:
        return owners
    data = load(db)
    if not data:
        return None
    school = _school()

    named = _named(data, text)
    if named:
        return "\n".join(f"**{n}** is {w} at {school}." for n, w in named) + SOURCE

    subjects = subjects_in(text)
    staffy = _STAFF_WORD.search(text)
    # "then geog", "and history?" after a question about who teaches something
    if not subjects and previous and _HEAD.search(text) and len(text.split()) <= 6:
        latest = None  # the subject asked about last, in a chain that began with a staff question
        for q in previous:
            if _PRIVATE.search(q) or not subjects_in(q):
                break
            latest = latest or subjects_in(q)
            if _STAFF_WORD.search(q):
                return "\n\n".join(_subject_answer(data, s, True, False) for s in latest) + SOURCE
    if subjects and not staffy and previous:
        if len(text.split()) > 8:
            return None
        before = None
        for q in previous:  # newest first, through short follow-ups like "then geog"
            if _PRIVATE.search(q):
                return None
            if subjects_in(q) and _STAFF_WORD.search(q):
                before = q
                break
            if not (subjects_in(q) and len(q.split()) <= 8):
                return None
        if before is None:
            return None
        staffy = True
        text = f"{text} {before if _HEAD.search(before) and not _TEACHERS.search(before) else 'teachers'}"
    if subjects and staffy:
        only_head = bool(_HEAD.search(text)) and not _TEACHERS.search(re.sub(r"\bwho\b", "", text, flags=re.I))
        count = bool(_COUNT.search(text))
        return "\n\n".join(_subject_answer(data, s, only_head, count) for s in subjects) + SOURCE

    if re.search(r"\badministrat(ors?|ion)\b|\badmin team\b|school leaders(hip)?\b", text, re.I):
        return _list(f"The administrators of {school}, as listed on the staff page:",
                     [f"{a['role']}: **{a['name']}**" for a in data["admin"]]) + SOURCE
    if re.search(r"\b(all|list|who are)\b.{0,20}\b(hods|heads of department)\b|\bheads of departments?\b", text, re.I):
        return _list(f"The heads of department at {school}:",
                     [f"{h['subject'] or h['dept']}: **{h['name']}**" for h in data["hods"]]) + SOURCE
    if re.search(r"\b(all|list|every|names of)\b.{0,20}\b(the )?(teachers|teaching staff)\b|\bteaching staff\b", text, re.I):
        by: dict[str, list[str]] = {}
        for t in data["teachers"]:
            by.setdefault(t["subject"], []).append(t["name"])
        for h in data["hods"]:
            if h["subject"]:
                by.setdefault(h["subject"], []).insert(0, f"{h['name']} (HOD)")
        return _list(f"The teachers of {school} by subject:",
                     [f"**{s}**: {', '.join(n)}" for s, n in sorted(by.items())]) + SOURCE
    if re.search(r"\b(who|which|name|list|tell)\b", text, re.I):
        role = _role_answer(data, text)
        if role:
            return role + SOURCE
    return None
