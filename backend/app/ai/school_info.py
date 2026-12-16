"""What Tusome AI knows about the school itself.

The facts come only from the school's public website (its about pages, written up in
data/school/about.md, and the site's public knowledge feed: fee structures, term programmes,
staff roles, clubs, programmes, news). Nothing private is taken: named high achievers, student
essays and exam results are left out. scripts/import_school_site.py refreshes them.

When a question is about the school, the cards that match it best are given to the model with
the question, and the model is told to answer from them only. The model itself is not retrained,
so a change on the website reaches the assistants at the next import, and they never answer from
a guess."""

import difflib
import html
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import BACKEND_DIR, get_settings
from ..models import SchoolFact, utcnow

ABOUT_FILE = BACKEND_DIR / "data" / "school" / "about.md"
# Feed entries that are about named learners or their own writing: never imported.
SKIP_KINDS = {"achiever", "voice", "results"}
STAFF_DATA = "_staff"  # the staff page as data, for answers built in code (never searched as text)
CARD_CHARS = 1400  # long documents (term programmes, fee structures) are cut into cards this size
CONTEXT_CHARS = 3200  # how much school information goes with one question

# A question about the school (rather than a school subject).
_ABOUT_SCHOOL = re.compile(
    r"\b(st\.?\s*mark'?s?|smacon|namagoma|smosa|(our|the|this|my|your) (school|college)|school'?s\b|"
    r"head\s?teacher|head\s?master|head\s?mistress|deputy|directors?\b|bursar|chaplain|principal|"
    r"board of governors|motto|anthem|core values|mission|vision|school uniform|what (do|should) (students|learners|we) wear|"
    r"fees?\b|tuition|admissions?|apply|enrol|join (the|your|this) school|(school|boarding|personal|admission) requirements|"
    r"what to bring|\bbring\b.{0,40}\b(school|boarding|term|boarder)|new (students?|learners?|boarders?)|boarders?\b|"
    r"boarding|day scholars?|visitation|reporting (day|date)|"
    r"(students?|learners?|s\.?\s?[1-6]|senior (one|two|three|four|five|six)) (report|reports|reporting|go back|return|come back)|"
    r"report(ing)? (back|to school|date|day)|holidays?|half[\s-]?term|end of term|"
    r"\bterm (one|two|three|i{1,3}|[123])\b|(first|second|third) term|"
    r"term (one|two|three|i{1,3}|[123])\b.{0,15}\b(program|programme|calendar|dates?|begins?|starts?|ends?|opens?|closes?)|"
    r"(school|term) (calendar|program|programme|rules|clubs?|hours|location|address|contacts?|phone|email|website|trip)|"
    r"clubs?\b|cantata|inspiration night|sports day|old students|alumni|located|location|where is|"
    r"phone number|contact (the|you|them)|hods?\b|heads? of department|d\.?o\.?s\b|director of studies|"
    r"who (teaches|is the|are the)|staff|prefects?|founded|history of (the|our) school|"
    r"\b(who|which)\b[^?]{0,40}\bteach\w*|list (all |of )?(the )?(teachers|administrators|staff)|teachers? (of|for) \w+|"
    r"(ict|physics|chemistry|biology|maths?|mathematics|mtc|english|geography|history|kiswahili|luganda|art|"
    r"agric\w*|entrepreneurship|economics|cre|ire|general paper|literature|p\.?e) (teachers?|department|hod)|"
    r"head of (the )?\w+( \w+)? department|administrators?|administration|librarian|matrons?|wardens?|accountant|"
    r"cashier|secretary|security guards?|lab technicians?|employee of the week|\bpro\b|public relations|"
    r"gallery|school portal|smacon media|e-?voting|cyber ?monitor|tusome|student voice|circulars?|uneb results|"
    r"school (performance|systems)|guidance|chapel|mentorship|girl[\s-]?boy talk|christmas cantata)\b",
    re.I,
)
_STOP = set(
    "the a an and or of to in on for at by is are was were be been it its this that these those what which who whom "
    "how when where why do does did can could should would will shall may might must i you we they he she our your "
    "their my me us them all every please tell about give show list name school college smacon mark marks namagoma st".split()
)


# A school task, not a question about the school: an activity of integration or exam item set
# "in the school" ("The school's Security Committee is concerned ... design a device"). The school
# is only its setting, so the website's facts are not sent with it.
_TASK = re.compile(r"\b(scenario|design|draw|sketch|calculate|derive|prove|construct|"
                   r"as an? (s\.?\s?[1-6]|senior \w+|\w+ (student|learner))|you are (an? )?(student|learner))\b", re.I)


def is_task(question: str) -> bool:
    return len(question) > 280 or bool(_TASK.search(question))


def about_school(question: str) -> bool:
    """A question asking about the school itself (fees, leaders, dates, rules). Tusome AI is mostly
    for subject content, so only a short, direct question counts, never a task set in the school."""
    return len(question) <= 200 and bool(_ABOUT_SCHOOL.search(question)) and not is_task(question)


# Ways of writing the same thing, made one before matching.
_SAME = [
    (r"head\s*(teacher|master|mistress)s?|\bh/?m\b", "headteacher"),
    (r"\bhods?\b|heads? of (the )?(\w+ )?departments?", r"headofdepartment \2"),
    (r"\bd\.?o\.?s\b|directors? of studies", "directorofstudies"),
    (r"\bo[\s-]?level\b|\bs\.?\s?[1-4]\b|senior (one|two|three|four)", "olevel"),
    (r"\ba[\s-]?level\b|\bs\.?\s?[56]\b|senior (five|six)", "alevel"),
    (r"\bold students?\b|\bsmosa\b|\balumni\b", "alumni"),
    (r"\bwhere\b", "location"),
    (r"\bteach(er|ers|es|ing)?\b", "teach"),
    (r"\bmaths?\b|\bmtc\b", "mathematics"),
    (r"\badmin(istrators?|istration)?\b", "administration"),
    (r"\basst\.?(?=\s)", "assistant"),
    (r"\blibrar(ian|ians|y)\b", "library"),
    (r"\bpro\b|public relations( officer)?", "publicrelations"),
    (r"\bent\b", "entrepreneurship"),
    (r"computer studies", "ict"),
    (r"\bswahili\b", "kiswahili"),
    (r"\bp\.?\s?e\b|physical education", "physicaleducation"),
    (r"\bgp\b|general paper", "generalpaper"),
    (r"christian religious education", "cre"),
    (r"islamic religious education", "ire"),
    (r"\bbio\b", "biology"), (r"\bchem\b", "chemistry"), (r"\bphy\b", "physics"), (r"\bgeog?\b", "geography"),
    (r"\bagric\b", "agriculture"), (r"\becon\b", "economics"), (r"\bhist\b", "history"), (r"\beng\b", "english"),
    (r"\bbring\b|\bpersonal needs\b", "requirement"),
]


def _stem(w: str) -> str:
    """A light word-ending cut, so located/location, fees/fee and clubs/club match."""
    for end in ("ations", "ation", "ions", "ion", "ing", "ed", "es", "s"):
        if len(w) > len(end) + 3 and w.endswith(end):
            return w[: -len(end)]
    return w


def _terms(text: str) -> list[str]:
    text = text.lower().replace("’", "'").replace("'s", "")
    for pattern, word in _SAME:
        text = re.sub(pattern, f" {word} ", text)
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", text) if len(w) > 1 and w not in _STOP]


# ------------------------------------------------------------ building the cards
@dataclass
class Card:
    kind: str
    title: str
    text: str
    url: str | None = None


def strip_html(text: str) -> str:
    """Page content from the website's API as plain text (paragraphs kept as lines)."""
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr)>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "- ", text)
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _clean(text: str) -> str:
    # The website stores some curly quotes and dashes as the "unknown character" sign.
    text = re.sub(r"(?<=\w)�(?=\w)", "’", text).replace("�", "-")
    text = text.replace("\r", "").replace(" ", " ")
    lines = [" ".join(line.split()) for line in text.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def _chunks(title: str, text: str, size: int = CARD_CHARS) -> list[tuple[str, str]]:
    """A long text cut into cards at line breaks; each card keeps the document's title."""
    if len(text) <= size:
        return [(title, text)]
    parts, cur = [], ""
    for line in text.split("\n"):
        if cur and len(cur) + len(line) + 1 > size:
            parts.append(cur)
            cur = ""
        cur = f"{cur}\n{line}" if cur else line
    if cur:
        parts.append(cur)
    return [(f"{title} (part {i} of {len(parts)})", p) for i, p in enumerate(parts, start=1)]


def about_cards(path: Path = ABOUT_FILE) -> list[Card]:
    """The '##' sections of about.md, one card each."""
    if not path.exists():
        return []
    cards = []
    for block in re.split(r"(?m)^## ", path.read_text(encoding="utf-8"))[1:]:
        title, _, body = block.partition("\n")
        if body.strip():
            cards.append(Card("about", title.strip(), _clean(body)))
    return cards


def feed_cards(sources: list[dict], site: str, skip: set[str] = frozenset()) -> list[Card]:
    """The website's public knowledge feed (GET /api/public/chatbot-knowledge) as cards.

    skip: kinds read from fuller pages instead (staff, from the staff page)."""
    site = site.rstrip("/")
    cards: list[Card] = []
    events: list[str] = []
    board: list[str] = []
    for s in sources:
        kind = str(s.get("kind") or "").lower()
        title = _clean(str(s.get("title") or ""))
        text = _clean(str(s.get("text") or ""))
        url = s.get("url")
        url = f"{site}{url}" if isinstance(url, str) and url.startswith("/") else None
        if kind in SKIP_KINDS or kind in skip or not title:
            continue
        if kind == "event":
            when = s.get("date") or ""
            events.append(f"{when}: {title}" + (f" ({text})" if text and text != title else ""))
        elif kind == "staff":
            cards.append(Card("staff", title, f"{title}: {text or 'staff member'} at St. Mark's College Namagoma.", url))
        elif kind == "board":
            cards.append(Card("board", title, f"{title}: {text} (Board of Governors).", url))
            board.append(f"- {title}: {text}")
        elif kind == "alumni":
            cards.append(Card("alumni", title, f"{title}, an old student (SMOSA): {text}", url))
        elif text:
            date = f" ({s['date']})" if s.get("date") else ""
            for t, body in _chunks(title + date, text):
                cards.append(Card(kind, t, body, url))
    if board:
        cards.append(Card("staffgroup", "Board of Governors: all board members",
                          "Members of the Board of Governors of St. Mark's College Namagoma, from the school's "
                          "Board Members page:\n" + "\n".join(board), f"{site}/board-members"))
    if events:
        events.sort()
        for t, body in _chunks("School calendar: dates and events", "\n".join(events)):
            cards.append(Card("calendar", t, body, f"{site}/academics/school-calendar"))
    return cards


# ------------------------------------------------------------ staff (GET /api/public/staff)
# Short forms used on the staff page, written out so a question in either form finds them.
_SUBJECT_NAMES = {"ent": "Entrepreneurship", "maths": "Mathematics", "math": "Mathematics", "mtc": "Mathematics",
                  "ict": "ICT", "cre": "CRE", "ire": "IRE", "pe": "Physical Education", "gp": "General Paper"}
_SUBJECT_LONG = {"ICT": "ICT (computer studies)", "CRE": "CRE (Christian Religious Education)",
                 "IRE": "IRE (Islamic Religious Education)", "General Paper": "General Paper (GP)",
                 "Mathematics": "Mathematics (maths)", "Physical Education": "Physical Education (PE)"}
_SUBJECTS = {"Physics", "Chemistry", "Biology", "Mathematics", "English", "Literature", "Geography", "History",
             "ICT", "Kiswahili", "Luganda", "French", "Art", "Music", "Agriculture", "Entrepreneurship", "Economics",
             "CRE", "IRE", "General Paper", "Physical Education", "Technology and Design", "Nutrition"}
_ROLE_NAMES = [
    (r"^deputy h/?m admin\w*$", "Deputy Head Teacher (Administration)"),
    (r"^deputy h/?m academics?$", "Deputy Head Teacher (Academics)"),
    (r"^pro$", "Public Relations Officer (PRO)"),
    (r"^asst\.? dos (.+)$", r"Assistant Director of Studies (Assistant DOS), \1"),
    (r"^dos (.+)$", r"Director of Studies (DOS), \1"),
]


def _person(name: str) -> str:
    name = " ".join(name.split())
    return name.title() if name.isupper() else name


def _role(text: str) -> str:
    t = " ".join(text.split())
    for pattern, full in _ROLE_NAMES:
        if re.match(pattern, t, re.I):
            return re.sub(pattern, full, t, flags=re.I)
    return t


def _subject_parts(dept: str) -> tuple[str, list[str]]:
    """'Physics/Warden' -> ('Physics', ['warden'])."""
    parts = [p.strip() for p in dept.split("/") if p.strip()]
    subject = _SUBJECT_NAMES.get(parts[0].lower(), parts[0]) if parts else ""
    return subject, [p.lower() for p in parts[1:]]


def staff_cards(groups: dict, site: str) -> list[Card]:
    """The staff page: who leads the school, each department's head and teachers, and everyone else.

    Grouped cards answer 'who teaches physics?' or 'list the administrators' in one piece; a card
    per person answers 'who is Kisekka James?'."""
    url = site.rstrip("/") + "/staff"
    school = "St. Mark's College Namagoma"
    cards: list[Card] = []
    admin = [( _person(s["name"]), _role(s.get("department") or "")) for s in groups.get("Administrator", [])]
    hods = [(_person(s["name"]), " ".join((s.get("department") or "").split())) for s in groups.get("Head of Department", [])]
    teaching = [(_person(s["name"]), s.get("department") or "") for s in groups.get("Teaching Staff", [])]
    office = [(_person(s["name"]), " ".join((s.get("department") or "").split())) for s in groups.get("Non Teaching Staff", [])]
    support = [(_person(s["name"]), " ".join((s.get("department") or "").split())) for s in groups.get("Support Staff", [])]

    subjects: dict[str, list[str]] = {}
    for name, dept in teaching:
        subject, extra = _subject_parts(dept)
        subjects.setdefault(subject, []).append(name + (f" (also a {', '.join(extra)})" if extra else ""))
        role = f"{subject} teacher" + (f" and {' and '.join(extra)}" if extra else "")
        cards.append(Card("staff", name, f"{name}: {role} at {school} (teaching staff).", url))
    head_of: dict[str, str] = {}
    for name, dept in hods:
        subject, _ = _subject_parts(dept)
        if subject in subjects or subject in _SUBJECTS:
            head_of[subject] = name
            role = f"Head of the {subject} department (HOD {subject})"
        elif re.search(r"master$", dept, re.I):
            role = dept  # Exams Master, Staff Room Master
        else:
            role = f"Head of {dept.lower()}"  # security, procurement, kitchen staff
        cards.append(Card("staff", name, f"{name}: {role} at {school}.", url))
    for name, role in admin:
        cards.append(Card("staff", name, f"{name}: {role} at {school} (school administration).", url))
    for name, role in office + support:
        cards.append(Card("staff", name, f"{name}: {role} at {school} (non-teaching staff).", url))

    if admin:
        lines = "\n".join(f"- {role}: {name}" for name, role in admin)
        cards.append(Card("staffgroup", "School administrators (administration team)",
                          f"The administrators of {school}, as listed on the school's staff page:\n{lines}\n"
                          "The school's directors (owners) are Omuk. DG Daniel Mukasa Ddamulira and Canon Alice Ddamulira.", url))
    if hods:
        lines = "\n".join(f"- {dept}: {name}" for name, dept in hods)
        cards.append(Card("staffgroup", "Heads of department (HODs), full list",
                          f"Heads of department at {school}, as listed on the school's staff page:\n{lines}", url))
    for subject in sorted(set(subjects) | {s for s in head_of}):
        names = subjects.get(subject, [])
        label = _SUBJECT_LONG.get(subject, subject)
        head = head_of.get(subject)
        text = (f"Who teaches {label} at {school} (the {subject} department), from the school's staff page.\n"
                + ("" if head else f"No head of the {subject} department is listed on the website.\n")
                + (f"All {len(names) + bool(head)} {subject} teachers:\n"
                   + "\n".join(f"- {n}" for n in ([f"{head} (head of department, HOD {subject})"] if head else []) + names)
                   if names or head else ""))
        cards.append(Card("staffgroup", f"{subject} department: {subject} teachers", text.strip(), url))
    cards.append(Card(STAFF_DATA, "Staff page (structured)", json.dumps({
        "admin": [{"name": n, "role": r} for n, r in admin],
        "hods": [{"name": n, "dept": d, "subject": _subject_parts(d)[0] if _subject_parts(d)[0] in head_of else None}
                 for n, d in hods],
        "teachers": [{"name": n, "subject": _subject_parts(d)[0], "extra": _subject_parts(d)[1]} for n, d in teaching],
        "office": [{"name": n, "role": r} for n, r in office],
        "support": [{"name": n, "role": r} for n, r in support],
    }), url))
    if subjects:
        lines = "\n".join(f"- {subject}: {', '.join(n.split(' (')[0] for n in names)}"
                          for subject, names in sorted(subjects.items()))
        for t, body in _chunks("All teaching staff by subject",
                               f"Teaching staff of {school} by subject (heads of department are listed separately):\n{lines}"):
            cards.append(Card("staffgroup", t, body, url))
    for title, people, what in (("Non-teaching staff (office, accounts, library, ICT)", office, "non-teaching staff"),
                                ("Support staff (security, matrons, kitchen, compound)", support, "support staff")):
        if people:
            lines = "\n".join(f"- {role}: {name}" for name, role in people)
            cards.append(Card("staffgroup", title, f"The {what} of {school}, from the school's staff page:\n{lines}", url))
    return cards


def replace_all(db: Session, cards: list[Card]) -> int:
    db.query(SchoolFact).delete()
    now = utcnow()
    for c in cards:
        db.add(SchoolFact(kind=c.kind, title=c.title[:255], text=c.text, url=(c.url or None), updated_at=now))
    db.commit()
    _INDEX.clear()
    return len(cards)


# ------------------------------------------------------------ finding the right cards
_INDEX: dict = {}


def _index(db: Session) -> dict:
    """Word counts for every card (kept in memory until the cards change)."""
    stamp = db.execute(select(func.count(SchoolFact.id), func.max(SchoolFact.updated_at))).one()
    if _INDEX.get("stamp") != tuple(stamp):
        rows = db.scalars(select(SchoolFact).where(SchoolFact.kind != STAFF_DATA)).all()
        docs = [(r, Counter(_terms(r.title)), Counter(_terms(r.text))) for r in rows]
        df = Counter(t for _, a, b in docs for t in set(a) | set(b))
        _INDEX.clear()
        _INDEX.update(stamp=tuple(stamp), docs=docs, df=df, n=max(len(docs), 1))
    return _INDEX


def _known(idx: dict, term: str) -> str:
    """A word the cards never use, read as the closest one they do ("phyisc" -> "physic"), so a
    typing slip does not leave only the generic words of the question to match on."""
    if term in idx["df"] or len(term) < 4 or term.isdigit():
        return term
    if "vocab" not in idx:
        idx["vocab"] = [t for t in idx["df"] if len(t) >= 4 and not t.isdigit()]
    near = difflib.get_close_matches(term, idx["vocab"], n=1, cutoff=0.8)
    return near[0] if near else term


def search(db: Session, question: str, budget: int = CONTEXT_CHARS) -> list[SchoolFact]:
    idx = _index(db)
    asked = {_known(idx, t) for t in _terms(question)}
    if not asked or not idx.get("docs"):
        return []
    scored = []
    for row, title, text in idx["docs"]:
        score = 0.0
        for t in asked:
            if t in title or t in text:
                idf = math.log(1 + idx["n"] / (1 + idx["df"][t]))
                score += idf * (3 * min(title[t], 1) + min(text[t], 3))
        if score > 0:
            # The about pages and the grouped staff lists are the school's own summaries: a small preference.
            scored.append((score * (1.3 if row.kind in ("about", "staffgroup") else 1.0), row))
    scored.sort(key=lambda x: -x[0])
    if not scored:
        return []
    top = scored[0][0]
    out, used = [], 0
    for score, row in scored:
        if score < top * 0.35:  # much weaker matches only crowd out the answer
            break
        size = len(row.title) + len(row.text) + 4
        if used + size > budget and out:
            continue
        out.append(row)
        used += size
        if used >= budget:
            break
    return out


def names_someone(db: Session, question: str) -> bool:
    """True when the question names a member of staff or of the board (two parts of the name)."""
    idx = _index(db)
    if "names" not in idx:
        idx["names"] = [set(re.findall(r"[a-z]{3,}", r.title.lower())) for r, _, _ in idx.get("docs", [])
                        if r.kind in ("staff", "board")]
    words = set(re.findall(r"[a-z]{3,}", question.lower()))
    return any(len(name & words) >= 2 for name in idx["names"])


_FOLLOW_UP = re.compile(r"^\W*(and|what about|how about|those|these|that|they|them|it|no|not|wrong|but|also|then|"
                        r"what of|same for|for|then|the|now|ok|okay|tell me|give me)\b", re.I)
_QUESTION_WORD = re.compile(r"^\W*(what|how|why|when|where|who|which|is|are|can|does|do|did|was|were|will|should)\b", re.I)
_NEW_TASK = re.compile(r"^\W*(explain|solve|calculate|define|describe|write|find|prove|summari[sz]e|translate)\b", re.I)


def _follow_up(question: str) -> bool:
    """A short reply that continues the last question rather than asking something new."""
    if _NEW_TASK.match(question):
        return False
    if _FOLLOW_UP.match(question):
        return True
    # "then tell me for history" continues the last question; "What is photosynthesis?" is a new one.
    return len(question.split()) <= 8 and not _QUESTION_WORD.match(question)


def school_context(db: Session, question: str, previous: str | list[str] | None = None) -> str | None:
    """School information to send with a question about the school, or None.

    previous: the user's last questions in the conversation, newest first. A short follow-up to a
    school question ("and chemistry?", "then geog", "then tell me for history") counts as one too."""
    if is_task(question):  # an exercise or scenario set in a school: subject content only
        return None
    asks = about_school(question) or names_someone(db, question)
    earlier = [previous] if isinstance(previous, str) else list(previous or [])
    previous = None
    if not asks and _follow_up(question):
        for q in earlier:  # the latest real school question, through a chain of follow-ups
            if about_school(q) or names_someone(db, q):
                previous = q
                break
            if not _follow_up(q):
                break
    follow = previous is not None
    if not asks and not follow:
        return None
    # A follow-up is searched on its own words first ("then history?" must find History, not the
    # subject asked before); only one that names nothing new ("who heads it?") uses the last question.
    hits = search(db, question)
    if follow and not hits:
        hits = search(db, f"{question} {previous}")
    if not db.scalar(select(func.count(SchoolFact.id))):
        return None  # nothing imported yet: the assistant answers as before
    name = get_settings().school_name.strip() or "the school"
    contact = db.scalar(select(SchoolFact).where(SchoolFact.title.like("Contact%")))
    if contact is not None and contact not in hits:
        hits.append(contact)  # so "I don't know" can always say who to ask
    cards = "\n\n".join(f"[{r.title}]\n{r.text}" for r in hits)
    return (
        f"Information about {name} from the school's public website. For questions about the school, answer "
        "only from this information, in your own words. If the answer is not here, say you do not have that "
        "information and suggest contacting the school office (details below); never guess names, dates, fees "
        "or figures. When you list people, list every one given, once: no summary sentence that names them "
        "again. Call people by name or title, not he or she. For anything else (lessons, subjects, topics, "
        "schemes, teaching), ignore this information and answer from your own knowledge; never say the "
        "website does not list it.\n\n" + cards
    )
