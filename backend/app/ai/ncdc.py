"""NCDC (Uganda) lesson plans and schemes of work.

The layout is fixed here, in code, copied from the school's own NCDC lesson
plans; the model only fills in the cells (its answer is forced to match a
JSON schema). The NCDC lists (generic skills, values, cross-cutting issues,
key learning outcomes) are schema choices, so the model cannot invent
names that are not in the curriculum. Theme, topic and competency come from
the curriculum imported from Tusome whenever the request names a subject
and class that are in it, in the curriculum's exact words.

Only staff (teachers, heads of department, administrators) may have these
made; a learner's request is refused in code, before the model is called."""

import json
import re
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import CurriculumTopic, Role, User
from . import plan_layout
from .plan_layout import METHODS, RESOURCES  # noqa: F401  (the school's defaults)

STAFF = {Role.teacher.value, Role.hod.value, Role.admin.value}

GENERIC_SKILLS = [
    "Critical thinking and problem-solving",
    "Creativity and innovation",
    "Communication",
    "Co-operation and self-directed learning",
    "Mathematical computation",
    "ICT proficiency",
]
VALUES = [
    "Respect for humanity and environment",
    "Honesty, uphold and defend the truth at all times",
    "Justice and fairness in dealing with others",
    "Hard work for self-reliance",
    "Integrity",
    "Creativity and innovativeness",
    "Social responsibility",
    "Social harmony",
    "National unity",
    "Patriotism",
]
CROSS_CUTTING = [
    "Environmental awareness",
    "Health awareness",
    "Life skills",
    "Mixed abilities and involvement",
    "Socio-economic issues",
    "Citizenship and patriotism",
]
KEY_OUTCOMES = [
    "Self-assured individuals",
    "Responsible and patriotic citizens",
    "Lifelong learners",
    "Positive contributors to society",
]
TEACHER_HEAD = "Teacher Activity (Observation, Conversation, Product)"
LEARNER_HEAD = "Learners' Activity (Discovery, Explanatory, Analysis and Application)"
SELF_ASSESSMENT = "[To be completed after the lesson based on how many learners achieved the learning outcomes with ease]."

# Subject names as teachers write them -> the curriculum's subject codes.
SUBJECTS = [
    (r"sub(sidiary)?[\s.-]*math(s|ematics)?|sub[\s.-]*mtc", ("SUB-MTC", "SUM-MTC"), "Subsidiary Mathematics"),
    (r"math(s|ematics)?|\bmtc\b", ("MTC",), "Mathematics"),
    (r"physics|\bphy\b", ("PHY",), "Physics"),
    (r"chemistry|\bchem\b", ("CHEM",), "Chemistry"),
    (r"biology|\bbio\b", ("BIO",), "Biology"),
    (r"geography|\bgeog?\b", ("GEOG",), "Geography"),
    (r"history|\bhist\b", ("HIST",), "History"),
    (r"english|\beng\b", ("ENG",), "English Language"),
    (r"literature|\blit\b", ("LIT",), "Literature in English"),
    (r"agricultur(e|al)|\bagric\b", ("AGRIC",), "Agriculture"),
    (r"entrepreneurship|\bent\b", ("ENT",), "Entrepreneurship"),
    (r"economics|\becon\b", ("ECON",), "Economics"),
    (r"\bict\b|computer studies|information (and|&) communication", ("ICT",), "ICT"),
    (r"christian religious|\bcre\b", ("CRE",), "Christian Religious Education"),
    (r"islamic religious|\bire\b", ("IRE",), "Islamic Religious Education"),
    (r"physical education|\bp\.?\s?e\b", ("P.E",), "Physical Education"),
    (r"technical drawing|\bt\.?\s?d\b", ("T.D",), "Technical Drawing"),
    (r"general paper|\bgp\b", ("GP",), "General Paper"),
]

_MAKE = r"(make|write|prepare|generate|create|draft|design|develop|produce|plan|give|send|need|want|help me|do)"
# Spelt the way people type them too: "scheem of work", "sheme of works", "lession plan", "lesson pln".
_SCHEME = r"s(?:c?h|k)e+m(?:e|es|s)?[\s-]*(?:of|0f|for)?[\s-]*w[ou]rks?"
_LESSON = r"less?i?o+n+s?[\s-]*pl[ae]?a?ns?"
_PLAN = rf"({_LESSON}|{_SCHEME})"
PLAN_REQUEST = re.compile(rf"\b{_MAKE}\b.{{0,60}}\b{_PLAN}\b|\b{_PLAN}\b.{{0,40}}\b(for|on|about)\b", re.I)


_BARE = re.compile(r"^\W*(?:please\W+)?(?:generate|make|create|prepare|write|draft)\s+(?:(?:one|it|me)\s+)?(?:for|on)\b", re.I)


def wants(text: str) -> str | None:
    """'lesson_plan' or 'scheme_of_work' when the text asks for one to be made. 'generate for
    physics s.2' (nothing else named) is a lesson plan: that is what teachers make for a class."""
    if not PLAN_REQUEST.search(text):
        if _BARE.search(text) and (read_request(text).subject or read_request(text).class_level):
            return "lesson_plan"
        return None
    return "scheme_of_work" if re.search(_SCHEME, text, re.I) else "lesson_plan"


_AGAIN = re.compile(rf"^\W*(?:ok\W+|okay\W+|now\W+|please\W+|and\W+|then\W+)*(?:{_MAKE}|another|same|again|for|in|on|my name)\b", re.I)
# A change to the plan just made: "i mean number of pupils are 40", "make it week 5", "60 minutes".
_CHANGE = re.compile(r"\b(i mean|change|instead|make it|put|pupils|learners|students|boys|girls|week\s*\d|"
                     r"\d+\s*(minutes|mins|periods)|date|time|term\s*\w+|topics?|more|fewer|less)\b", re.I)
_QUESTION = re.compile(r"^\W*(what|why|how|who|when|where|which|explain|is|are|can you explain)\b", re.I)


def plan_kind(answer: str | None) -> str | None:
    """The kind of plan an answer is, by its title line (after any note such as "Saved for your ...")."""
    m = re.search(r"(?m)^#\s.*?(SCHEME OF WORK|LESSON PLAN)", (answer or "")[:1500].upper())
    return None if not m else "scheme_of_work" if m.group(1) == "SCHEME OF WORK" else "lesson_plan"


def follow_up(text: str, last_answer: str | None) -> str | None:
    """'generate for physics s.2, my name is ...' right after a plan: another plan of the same
    kind, not a question about that name. A real question ('what is a competency?') is not."""
    if not last_answer or _QUESTION.search(text):
        return None
    kind = plan_kind(last_answer)
    if kind and (_AGAIN.search(text) or read_request(text).subject or read_request(text).class_level
                 or teacher_name(text) or _CHANGE.search(text)):
        return kind
    return None


_NAME = re.compile(r"\b(?:my name is|i am|i'm|teacher(?:'s)?(?: name)?\s*(?:is|:)|name\s*:)\s+"
                   r"([A-Za-z][A-Za-z'.-]+(?:\s+(?!and\b|for\b|in\b|on\b|of\b|class\b|teaching\b|the\b)[A-Za-z][A-Za-z'.-]+){0,3})", re.I)


def teacher_name(text: str) -> str:
    """The name the person gives for the Teacher box ('my name is Namara Rauben'): anyone can
    make a plan for someone else, so it is used in place of the account's name."""
    m = _NAME.search(text)
    if not m:
        return ""
    name = m.group(1).strip(" .'-")
    if name.lower().split()[0] in {"a", "an", "the", "teaching", "making", "preparing", "asking", "not"}:
        return ""
    return " ".join(w if w.isupper() and len(w) > 1 else w[:1].upper() + w[1:].lower() for w in name.split())


def refusal(user: User, what: str) -> str:
    from .assistants import assistant_for

    a = assistant_for(user)
    kind = "Schemes of work" if what == "scheme_of_work" else "Lesson plans"
    return (f"I'm {a.name}, the assistant for {a.audience}. {kind} are prepared by teachers, so I can't make one "
            "for you. I'm happy to help you understand a topic, make study notes or practise with revision questions.")


# ------------------------------------------------------------ the request
@dataclass
class Request:
    subject_codes: tuple[str, ...] | None
    subject: str | None
    class_level: str | None  # "S.2"
    class_name: str | None  # as written, such as "S.2N"
    term: str | None  # "Term 2"
    weeks: int | None


def read_request(text: str) -> Request:
    codes = subject = None
    first = len(text) + 1
    for pattern, cs, name in SUBJECTS:  # the subject named first wins (a change comes before the old request)
        m = re.search(pattern, text, re.I)
        if m and m.start() < first:
            codes, subject, first = cs, name, m.start()
    cls = re.search(r"\b(?:s(?:enior)?\.?\s?)([1-6])\s?([a-z]{0,2})\b", text, re.I)
    level = f"S.{cls.group(1)}" if cls else None
    stream = cls.group(2).upper() if cls else ""
    if stream.lower() in {"on", "of", "in", "at", "to", "is", "it", "an", "as", "by", "or", "me", "my", "we", "be",
                          "do", "go", "so", "up", "no", "if", "and", "for", "the"}:
        stream = ""  # "s.2 on light": "on" is a word, not the stream
    name = f"S.{cls.group(1)}{stream}" if cls else None
    if level is None:  # "senior one", and Roman numerals: "S.I", "si", "S.IV"
        words = re.search(r"\bsenior\s+(one|two|three|four|five|six)\b", text, re.I)
        roman = re.search(r"\bs\.?\s?(vi|iv|v|iii|ii|i)\b", text, re.I)
        n = (["one", "two", "three", "four", "five", "six"].index(words.group(1).lower()) + 1 if words else
             {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6}[roman.group(1).lower()] if roman else None)
        if n:
            level = name = f"S.{n}"
    term = re.search(r"\bterm\s*([1-3]|one|two|three)\b", text, re.I)
    t = {"one": "1", "two": "2", "three": "3"}.get(term.group(1).lower(), term.group(1)) if term else None
    weeks = re.search(r"\b(\d{1,2})\s*(?:teaching\s+)?weeks\b", text, re.I)
    w = int(weeks.group(1)) if weeks and 1 <= int(weeks.group(1)) <= 20 else None
    return Request(codes, subject, level, name, f"Term {t}" if t else None, w)


def topics(db: Session, req: Request) -> list[CurriculumTopic]:
    if not req.subject_codes or not req.class_level:
        return []
    q = select(CurriculumTopic).where(CurriculumTopic.subject.in_(req.subject_codes),
                                      CurriculumTopic.class_level == req.class_level)
    rows = db.scalars(q.order_by(CurriculumTopic.term, CurriculumTopic.id)).all()
    if req.term:
        in_term = [r for r in rows if (r.term or "").lower() == req.term.lower()]
        return in_term or list(rows)
    return list(rows)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in {"and", "the", "for", "lesson", "plan", "with"}}


def best_topic(rows: list[CurriculumTopic], text: str) -> CurriculumTopic | None:
    asked = _words(text)
    scored = [(len(asked & _words(f"{r.topic} {r.theme or ''}")), r) for r in rows]
    scored = [s for s in scored if s[0] > 0]
    return max(scored, key=lambda s: s[0])[1] if scored else None


def nice(text: str | None) -> str:
    """Curriculum names are stored in capitals: 'TURNING EFFECTS OF FORCES' -> 'Turning Effects of Forces'."""
    if not text:
        return ""
    if text != text.upper():
        return text.strip()
    small = {"and", "of", "the", "in", "on", "by", "to", "a", "an", "for", "at"}
    words = text.replace('"', "'").lower().split()
    return " ".join(w if (i and w in small) else w[:1].upper() + w[1:] for i, w in enumerate(words))


def stage_of(class_level: str | None) -> str:
    return "Advanced Secondary Curriculum" if class_level in ("S.5", "S.6") else "Lower Secondary Curriculum"


def stage_short(class_level: str | None) -> str:
    return "ASC" if class_level in ("S.5", "S.6") else "LSC"


def references(level: str | None, subject: str | None) -> str:
    return " ".join(f"NCDC {stage_of(level)} {subject or ''} Syllabus, Learner's Textbook, Teacher's Guide.".split())


def lesson_references(level: str | None, subject: str | None) -> str:
    """As the school writes it: **Lower Secondary Curriculum (LSC) Physics Syllabus**, Learner's Textbook, Teacher's Guide."""
    syllabus = " ".join(f"{stage_of(level)} ({stage_short(level)}) {subject or ''} Syllabus".split())
    return f"**{syllabus}**, Learner's Textbook, Teacher's Guide."


def school_heading(what: str) -> str:
    school = get_settings().school_name.strip()
    return f"{school.upper()} {what}" if school else what


# ------------------------------------------------------------ helpers
# Every cell has a length limit: a small model sometimes repeats itself inside
# one string until it runs out of tokens, and the answer would not close.
_TEXT = {"type": "string", "maxLength": 300}
_SHORT = {"type": "string", "maxLength": 80}
_LONG = {"type": "string", "maxLength": 450}


def cell(v) -> str:
    return " ".join(str(v or "").replace("|", "/").split())


def whole(v, limit: int = 300) -> str:
    """A cell the model may have stopped in the middle of (at its length limit, or simply
    trailing off): end it at the last full sentence."""
    t = cell(v)
    if not t or t.endswith((".", "!", "?", ")", '"', "'")) and len(t) < limit - 10:
        return t
    end = max(t.rfind(". "), t.rfind("! "), t.rfind("? "), len(t) - 1 if t.endswith((".", "!", "?")) else -1)
    if end > len(t) // 3:
        return t[:end + 1]
    if len(t) < limit - 10:
        return t  # one unfinished sentence: better than nothing
    return t[:t.rfind(" ")].rstrip(",;:") + "..." if " " in t else t


_DATE = re.compile(
    r"\b(\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*,?\s+\d{4}"
    r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})\b", re.I)
_TIME = re.compile(r"\b\d{1,2}[:.]\d{2}\s*(?:[ap]\.?m\.?)?\s*(?:-|–|to)\s*\d{1,2}[:.]\d{2}\s*(?:[ap]\.?m\.?)?", re.I)


def details(request: str) -> dict:
    """Week, date, time, duration and number of pupils, read from the request itself: the model
    would invent them or put them in the wrong box. Anything not given is left for the teacher."""
    out = {"week": "", "date": "", "time": "", "pupils": "", "minutes": 80}
    if m := re.search(r"\bweek\s*(\d{1,2})\b", request, re.I):
        out["week"] = m.group(1)
    if m := _DATE.search(request):
        out["date"] = m.group(1)
    if m := _TIME.search(request):
        out["time"] = " ".join(m.group(0).replace("–", "-").split()).upper().replace(" TO ", " - ")
    if m := re.search(r"\b(\d{2,3})\s*(?:minutes|mins?)\b", request, re.I):
        out["minutes"] = min(max(int(m.group(1)), 10), 300)
    elif m := re.search(r"\b([1-4])\s*(?:periods|lessons)\b", request, re.I):
        out["minutes"] = 40 * int(m.group(1))
    boys = re.search(r"\b(\d{1,3})\s*boys|\bboys\s*:?\s*(\d{1,3})", request, re.I)
    girls = re.search(r"\b(\d{1,3})\s*girls|\bgirls\s*:?\s*(\d{1,3})", request, re.I)
    if boys or girls:
        out["pupils"] = ", ".join(f"{k}: {m.group(1) or m.group(2)}" for k, m in (("Boys", boys), ("Girls", girls)) if m)
    elif m := re.search(r"\b(\d{1,3})\s*(?:pupils|learners|students)\b|\b(?:pupils|learners|students)\s*"
                        r"(?:are|is|of|:|=)?\s*(\d{1,3})\b", request, re.I):
        out["pupils"] = m.group(1) or m.group(2)
    return out


def split_minutes(asked: list[int], total: int) -> list[int]:
    """Phase times that add up to the lesson's duration, in whole 5 minutes where possible."""
    asked = [max(1, int(m or 1)) for m in asked]
    if not asked:
        return []
    if sum(asked) == total:
        return asked
    raw = [m * total / sum(asked) for m in asked]
    out = [max(5, int(round(r / 5)) * 5) if total >= 5 * len(asked) else max(1, round(r)) for r in raw]
    out[-1] += total - sum(out)
    if out[-1] < 1:  # rounding took too much from the last phase: take it back from the longest
        k = out.index(max(out[:-1]))
        out[k] += out[-1] - 1
        out[-1] = 1
    return out


def tidy(text: str, limit: int = 450, most: int = 3, drop: str | None = None) -> str:
    """One cell of the plan as the school writes it: no sentence twice (a small model repeats
    itself), at most `most` sentences, none starting with `drop` (the teacher's actions do not
    belong in the learners' column)."""
    seen, out = set(), []
    text = re.sub(r"(?i)(^|(?<=[.!?]\s))(teacher|learners?|students?)\s*:\s*", "", cell(text))
    for sent in re.split(r"(?<=[.!?])\s+", whole(text, limit)):
        key = re.sub(r"\W+", " ", sent.lower()).strip()
        if not key or key in seen or (drop and sent.lower().startswith(drop)):
            continue
        seen.add(key)
        out.append(sent)
        if len(out) == most:
            break
    return " ".join(out)


def _named(items, key: str, choices: list[str]) -> list[tuple[str, str]]:
    seen, out = set(), []
    for it in items or []:
        name = it.get(key) if isinstance(it, dict) else None
        if name in choices and name not in seen:
            seen.add(name)
            how = re.sub(r"(?i)^(students|learners)\s+(will be able to|should be able to|are able to|will|can)\s+", "", tidy(it.get("how"), most=1))
            out.append((name, how[:1].upper() + how[1:]))
    return out


# ------------------------------------------------------------ lesson plan
def lesson_schema(extra: list[str] | None = None) -> dict:
    pick = lambda choices: {"type": "string", "enum": choices}  # noqa: E731
    named = lambda key, choices, lo, hi: {  # noqa: E731
        "type": "array", "minItems": lo, "maxItems": hi,
        "items": {"type": "object", "properties": {key: pick(choices), "how": _TEXT}, "required": [key, "how"]},
    }
    return {
        "type": "object",
        "properties": {
            "subject": _SHORT, "class_name": _SHORT, "term": _SHORT,
            "theme": _SHORT, "topic": _SHORT, "competency": _TEXT,
            "generic_skills": named("skill", GENERIC_SKILLS, 2, 4),
            "values": named("value", VALUES, 1, 3),
            "cross_cutting_issue": named("issue", CROSS_CUTTING, 1, 1),
            "key_learning_outcomes": named("outcome", KEY_OUTCOMES, 2, 3),
            "prerequisite_knowledge": _TEXT, "learning_materials": _TEXT,
            "phases": {
                "type": "array", "minItems": 3, "maxItems": 6,
                "items": {"type": "object", "properties": {
                    "minutes": {"type": "integer"}, "stage": _SHORT, "teacher_activity": _LONG, "learners_activity": _LONG,
                }, "required": ["minutes", "stage", "teacher_activity", "learners_activity"]},
            },
            "assessment": {"type": "object", "properties": {"observation": _TEXT, "conversation": _TEXT, "product": _TEXT},
                           "required": ["observation", "conversation", "product"]},
            # the teacher's own sections, written last
            **{f"extra_{i}": _LONG for i in range(1, len(extra or []) + 1)},
        },
        "required": ["subject", "class_name", "term", "theme", "topic", "competency", "generic_skills", "values", "cross_cutting_issue",
                     "key_learning_outcomes", "prerequisite_knowledge", "learning_materials", "phases",
                     "assessment", *[f"extra_{i}" for i in range(1, len(extra or []) + 1)]],
    }


LESSON_PROMPT = (
    "Fill in an NCDC (National Curriculum Development Centre, Uganda) competence-based lesson plan for the lesson "
    "the user describes. Follow the NCDC approach: the lesson is learner-centred, learners discover, explain, "
    "analyse and apply; the teacher assesses through observation, conversation and product (triangulation).\n"
    "- competency: one sentence, 'The learner should be able to ...'.\n"
    "- For each generic skill, value, cross-cutting issue and key learning outcome, 'how' says in one short sentence "
    "how it shows in THIS lesson.\n"
    "- prerequisite_knowledge: the earlier topics and ideas this lesson builds on.\n"
    "- learning_materials: a short comma-separated list of the apparatus, objects and books the lesson uses.\n"
    "- phases: 3 to 5 phases in order, starting with greetings and introduction and ending with conclusion and "
    "recap; stage is a short name (such as 'Practical Investigation (Discovery)'); minutes add up to "
    "{minutes}; each activity is 1 to 3 sentences about this topic.\n"
    "- assessment: one sentence each for observation, conversation and product.\n\n"
    "Write it the way the school does:\n"
    "- Every sentence names real things from THIS topic: the real earlier topic learners recall, the real apparatus "
    "or specimens, the real example, the real key point and the real next topic. Never write vague words such as "
    "'the earlier idea', 'the main idea', 'an example', 'the key point' or 'the apparatus'.\n"
    "- Usually four phases: 'Greetings & Introduction' (about 5 minutes: greeting, roll call, a review of the earlier "
    "topic), a discovery phase such as 'Practical Investigation (Discovery)' (learners investigate in groups and "
    "report), 'Analysis & Harmonization' (discussion, demonstration, learners explain uses in daily life) and "
    "'Conclusion & Recap' (summary and a research task on the next topic).\n"
    "- Teacher activity sentences start with 'Teacher'; learners' activity sentences start with 'Learners' or 'In "
    "groups, learners'. Each sentence is said once."
)


def lesson_context(db: Session, user: User, request: str) -> tuple[str, dict]:
    """Extra prompt text from the curriculum, and the details code fills in itself."""
    req = read_request(request)
    layout = plan_layout.get(db, user, "lesson_plan")
    fixed: dict = {"teacher": cell(teacher_name(request) or user.full_name), "subject": req.subject, "class_name": req.class_name,
                   "term": req.term, "level": req.class_level, "layout": layout}
    asks = "".join(f"\n- extra_{i}: the teacher's own section '{e['name']}' for this lesson, 1 to 3 sentences."
                   for i, e in enumerate([e for e in layout.get("extra", []) if e.get("fill")], start=1))
    row = best_topic(topics(db, req), request)
    if row is None and req.subject_codes and req.class_level:
        row = best_topic(topics(db, Request(req.subject_codes, None, req.class_level, None, None, None)), request)
    if row is None:
        return asks, fixed
    fixed.update(theme=nice(row.theme), topic=nice(row.topic), term=fixed["term"] or row.term)
    comp = cell(row.competence)
    if comp:
        fixed["competency"] = f"The learner should be able to {comp[0].lower() + comp[1:]}".rstrip(".") + "."
    extra = (f"\n\nFrom the NCDC curriculum for {req.subject} {req.class_level}: theme '{fixed['theme']}', topic "
             f"'{fixed['topic']}', competency: {comp or 'not given'}. Plan the lesson for this topic and competency.")
    return asks + extra, fixed


def _materials(text) -> str:
    """The materials list once each: a small model can repeat 'mirrors, mirrors, mirrors...'."""
    seen, out = set(), []
    for item in re.split(r",\s*|;\s*", whole(text).rstrip(".")):
        item = item.strip(" .")
        key = item.lower().removeprefix("and ").strip()
        if key and key not in seen:
            seen.add(key)
            out.append(item)
    return ", ".join(out[:12]) + ("." if out else "")


def _who(how: str) -> str:
    """'Lifelong learners' + 'learners identify ...' -> 'Lifelong learners who identify ...'."""
    return re.sub(r"(?i)^(learners|students)\s+", "who ", how)


def lesson_md(d: dict, fixed: dict, request: str, partial: bool = False) -> str:
    """The lesson plan as Markdown. With `partial` (while the model is still writing) only the
    parts already finished are written, and each call's text starts with the previous call's,
    so the plan can be shown as it is written."""
    v = lambda k: cell(fixed.get(k) or d.get(k))  # noqa: E731
    layout = fixed.get("layout") or plan_layout.default("lesson_plan")
    off = set(layout.get("removed") or [])
    if not fixed.get("class_name") and not re.fullmatch(r"(?i)[SP]\.?\s?[1-7][A-Z]?", cell(d.get("class_name"))):
        d = {**d, "class_name": ""}  # no class given: left for the teacher, not guessed ("Form 4")
    info = details(request)
    minutes = info["minutes"]
    out = [f"# {school_heading('LESSON PLAN')}"]
    if partial and "generic_skills" not in d:  # the details above it are not all written yet
        return "\n".join(out)
    out += [
        "",
        f"| Week: | {info['week']} | Date: | {info['date']} |",
        "|---|---|---|---|",
        f"| Subject: | {v('subject')} | Time: | {info['time']} |",
        f"| Teacher: | {v('teacher')} | Duration: | {minutes} Minutes |",
        f"| Class: | {v('class_name')} | Number of pupils: | {info['pupils']} |",
        f"| Term: | {v('term')} | Theme: | {v('theme')} |",
        f"| Topic: | **{v('topic')}** | | |",  # the topic runs across the whole row
    ]
    comp = v("competency")
    if m := re.match(r"(?i)(the learner should be able to)\s+(.+?)\.?$", comp):
        comp = f"{m.group(1)} **{m.group(2)}**."
    out += ["", f"**Competency:** {comp}"]
    low = lambda h: h[:1].lower() + h[1:] if h else ""  # noqa: E731
    lists = [
        ("generic_skills", "skill", GENERIC_SKILLS),
        ("values", "value", VALUES),
        ("cross_cutting_issue", "issue", CROSS_CUTTING),
        ("key_learning_outcomes", "outcome", KEY_OUTCOMES),
    ]
    for key, name, choices in lists:
        if partial and key not in d:
            return "\n".join(out)
        items = _named(d.get(key), name, choices)
        if key in off:
            continue
        if key == "generic_skills":
            out += ["", "**Generic Skill(s):**", "", *[f"- **{n}:** {h}" for n, h in items]]
        elif key == "values":  # the school writes its values on one line
            joined = "; ".join(f"**{n}** ({low(h).rstrip('.')})" if h else f"**{n}**" for n, h in items)
            out += ["", "**Value(s):**", "", f"- {joined}."]
        elif key == "cross_cutting_issue":
            out += ["", "**Cross-cutting Issue(s):** " + "; ".join(f"**{n}:** {h}" for n, h in items)]
        else:
            out += ["", "**Key Learning Outcome(s):**", "",
                    *[f"- **{n}** {_who(low(h))}".rstrip() for n, h in items]]
    if partial and "phases" not in d:  # these short texts come just before the phases
        return "\n".join(out)
    middle = [
        "",
        "**Pre-Requisite Knowledge: Learners already have knowledge of:** "
        + re.sub(r"(?i)^((students|learners) (already |should )?(have|know)( a basic understanding of| knowledge of)?:?\s*|(learners )?(have )?already (studied|learnt|learned)\s+|none\.?$)", "",
                 re.sub(r"(?i)^(previous topics include:?|already (studied|learnt|learned)|the earlier topics? (and ideas )?(this lesson builds on )?(include|is|are):?)\s*", "",
                        tidy(d.get("prerequisite_knowledge"), most=2))),
        "",
        f"**Learning Materials:** {_materials(d.get('learning_materials'))}",
        "",
        f"**References:** {lesson_references(fixed.get('level'), v('subject'))}",
    ]
    for key, line in (("prerequisite_knowledge", 1), ("learning_materials", 3), ("references", 5)):
        if key in off:
            middle[line] = None
            middle[line - 1] = None
    out += [x for x in middle if x is not None]
    out += [
        "",
        "## Learning Phases and Activities",
        "",
        f"| Time | {TEACHER_HEAD} | {LEARNER_HEAD} |",
        "|---|---|---|",
    ]
    phases, seen = [], set()
    for p in d.get("phases") or []:
        key = cell(p.get("teacher_activity")).lower() if isinstance(p, dict) else ""
        if key and key not in seen:  # a small model sometimes writes the same phase twice
            seen.add(key)
            phases.append(p)
    asked = [max(1, int(p.get("minutes") or 1)) if str(p.get("minutes") or "").isdigit() else 1 for p in phases]
    # While writing, the model's own minutes; once all phases are known, fitted to the duration.
    for p, m in zip(phases, asked if partial else split_minutes(asked, minutes)):
        stage = cell(p.get("stage")).rstrip(":")
        teacher = tidy(p.get("teacher_activity"), drop="learners ")
        learners = tidy(p.get("learners_activity"), drop="teacher ")
        out.append(f"| {m} min | {f'**{stage}:** ' if stage else ''}{teacher} | {learners} |")
    if partial and "assessment" not in d:
        return "\n".join(out)
    a = d.get("assessment") or {}
    if "assessment" not in off:
        out += [
            "",
            "**Sample Assessment Strategy (Triangulation):**",
            "",
            f"- **Observation:** {tidy(a.get('observation'), most=1)}",
            f"- **Conversation:** {tidy(a.get('conversation'), most=1)}",
            f"- **Product:** {tidy(a.get('product'), most=1)}",
        ]
    n = 0
    for e in layout.get("extra") or []:  # the teacher's own sections
        if e.get("fill"):
            n += 1
            if partial and f"extra_{n}" not in d:
                return "\n".join(out)
            body = re.sub(rf"(?i)^\W*{re.escape(cell(e['name']))}\s*:\s*", "", tidy(d.get(f'extra_{n}'), most=3))
            out += ["", f"**{cell(e['name'])}:** {body}"]
        else:
            out += ["", f"**{cell(e['name'])}:** ", "", "_" * 60]
    if "self_assessment" not in off:
        out += ["", f"**Teacher Self-Assessment:** {SELF_ASSESSMENT}"]
    return "\n".join(out)


# ------------------------------------------------------------ scheme of work
# The school's scheme of work (its S.6 physics term one scheme): one block per topic, headed by the
# teacher, class, subject, term, topic (with its periods) and competency, then these columns.
SCHEME_COLUMNS = ["WEEK", "PERIOD", "LEARNING OUTCOME (The learner should be able to:)", "LEARNING OUTCOME FOCUS",
                  "METHODOLOGY", "TEACHING AND LEARNING RESOURCES", "EVIDENCE OF ACHIEVEMENT (The learner is able to:)",
                  "REFERENCE", "REMARKS"]
TERM_WORDS = {"1": "ONE", "2": "TWO", "3": "THREE"}

SCHEME_PROMPT = (
    "Plan an NCDC (Uganda) competence-based scheme of work, one entry per topic in teaching order, the way the school "
    "writes it.\n"
    "- periods: how many periods the topic takes (whole number, usually 4 to 24); weeks: how many weeks (1 to 3).\n"
    "- outcomes: 2 to 4 learning outcomes for the topic, each a phrase that finishes 'The learner should be able to' "
    "and starts with a small letter (such as 'know the activities a chemist does in industry' or 'understand how "
    "chemistry is used in medicine'), naming real content of THIS topic, ending with the kinds of learning in "
    "brackets: u (understanding), s (skills), gs (generic skills), v/a (values and attitudes).\n"
    "- resources: 2 to 5 teaching and learning resources for THIS topic (such as 'Chalkboard illustrations' or "
    "'charts showing the uses of chemistry in everyday life').\n"
    "- methods: 2 to 4 learner-centred techniques, each one sentence saying what it is used for in THIS topic, "
    "such as 'Group work will be used to develop communication and team work as learners discuss the uses of "
    "chemistry'."
)


def _focus(text, topic, outcome=None) -> list[str]:
    """The focus items once each, without the topic's own name, bare kinds '(u, s)' or single command words
    that a small model sometimes writes there."""
    seen, out = {cell(topic).lower()}, []
    said = set(re.findall(r"[a-z]{4,}", cell(outcome).lower()))
    for x in re.split(r";\s*|\n", whole(text, 450)):
        x = x.strip(" ;.")
        key = x.lower()
        if (not x or key in seen or len(key) < 4 or re.fullmatch(r"\(?[a-z]{1,2}(?:/[a-z])?(?:,\s*[a-z]{1,2}(?:/[a-z])?)*\)?", key)
                or re.fullmatch(r"(explain|describe|identify|state|define|investigate|apply|analy[sz]e|discuss|list|"
                                r"demonstrate|use|outline|compare)", key)):
            continue
        words = set(re.findall(r"[a-z]{4,}", key))
        if words and len(words & said) / len(words) >= 0.6:
            continue  # the outcome said again with another verb
        seen.add(key)
        out.append(x)
    return out[:8]


def _filled(layout: dict) -> list[str]:
    """Names of the teacher's own columns the AI fills in (the others are left blank)."""
    return [c["name"] for c in layout.get("columns", []) if c.get("key") == "custom" and c.get("fill")]


def scheme_schema(topic_names: list[str] | None, count: int | None, extra: list[str] | None = None) -> dict:
    sentences = lambda lo, hi, least: {"type": "array", "minItems": lo, "maxItems": hi,  # noqa: E731
                                       "items": {**_TEXT, "minLength": least}}
    extras = [f"extra_{i}" for i in range(1, len(extra or []) + 1)]
    item = {"type": "object", "properties": {
        "topic": {"type": "string", "enum": topic_names} if topic_names else _SHORT,
        "periods": {"type": "integer"}, "weeks": {"type": "integer"},
        # Lengths make the model write whole phrases, not just a verb ("Explain").
        "outcomes": sentences(2, 4, 25), "resources": sentences(2, 5, 6), "methods": sentences(2, 4, 30),
        **{k: _TEXT for k in extras},
    }, "required": ["topic", "periods", "weeks", "outcomes", "resources", "methods", *extras]}
    if not topic_names:  # no curriculum to take them from: the model names them and their competency
        item["properties"]["competency"] = _TEXT
        item["required"].insert(1, "competency")
    n = count or 4
    return {"type": "object", "properties": {
        "subject": _SHORT, "class_name": _SHORT, "term": _SHORT,
        "topics": {"type": "array", "minItems": n, "maxItems": n, "items": item},
    }, "required": ["subject", "class_name", "term", "topics"]}


_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                 "nine": 9, "ten": 10}


def topic_count(text: str) -> int | None:
    """'4 topics', 'like four topics in one term': how many topics the teacher wants (1 to 10)."""
    m = re.search(r"\b(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")\s+(?:more\s+|main\s+|different\s+)?topics?\b", text, re.I)
    if not m:
        return None
    n = _NUMBER_WORDS.get(m.group(1).lower()) or int(m.group(1))
    return n if 1 <= n <= 10 else None


def scheme_context(db: Session, user: User, request: str) -> tuple[str, dict, dict]:
    req = read_request(request)
    rows = topics(db, req)
    want = topic_count(request)
    if want and req.term and req.subject_codes and req.class_level and len({r.topic for r in rows}) < want:
        # The term has fewer topics than asked: the topics that follow it in the class's curriculum.
        year = topics(db, Request(req.subject_codes, req.subject, req.class_level, None, None, None))
        later = [r for r in year if (r.term or "") > req.term] + [r for r in year if (r.term or "") < req.term]
        have = {r.topic for r in rows}
        for r in later:
            if len({x.topic for x in rows}) >= want:
                break
            if r.topic not in have:
                rows.append(r)
                have.add(r.topic)
    layout = plan_layout.get(db, user, "scheme_of_work")
    extra_cols = _filled(layout)
    fixed = {"teacher": cell(teacher_name(request) or user.full_name), "subject": req.subject, "class_name": req.class_name,
             "term": req.term, "level": req.class_level, "by_topic": {}, "number": {}, "layout": layout,
             "year": scheme_year(request), "first_week": first_week(request)}
    fixed["term_start"] = term_start(request, fixed["year"], req.term or "")
    asks = "".join(f"\n- extra_{i}: what goes in the teacher's '{name}' column for that topic (short)."
                   for i, name in enumerate(extra_cols, start=1))
    if not rows:
        return asks, fixed, scheme_schema(None, want, extra_cols)
    by_topic: dict = {}
    for r in rows:
        by_topic.setdefault(nice(r.topic), r)
    by_topic = dict(list(by_topic.items())[:want or 8])
    # Topic numbers as in the year's curriculum for this class (Topic 21, 22 ...).
    year = topics(db, Request(req.subject_codes, req.subject, req.class_level, None, None, None))
    order = list(dict.fromkeys(nice(r.topic) for r in year))
    fixed.update(by_topic=by_topic, number={t: order.index(t) + 1 for t in by_topic if t in order})
    listing = "\n".join(f"- {name} (competency: {cell(r.competence)})" for name, r in by_topic.items())
    extra = (f"{asks}\n\nThe NCDC curriculum topics for {req.subject} {req.class_level}"
             f"{' ' + req.term if req.term else ''}, in order:\n{listing}\n")
    if want and want > len(by_topic):
        # Not enough in the curriculum: these first, then the model adds the topics that usually follow.
        extra += (f"Write {want} entries: these {len(by_topic)} first, in this order, then {want - len(by_topic)} more "
                  f"NCDC topics that come next for {req.subject} {req.class_level}, each with its competency.")
        return extra, fixed, scheme_schema(None, want, extra_cols)
    extra += "Write one entry for each, in this order."
    return extra, fixed, scheme_schema(list(by_topic), len(by_topic), extra_cols)


_KINDS = {"understanding": "u", "skills": "s", "skill": "s", "generic skills": "gs", "generic skill": "gs",
          "values and attitudes": "v/a", "values": "v", "attitudes": "a"}


def _kinds(outcome: str) -> str:
    """'... (understanding, skills)' -> '... (u, s)', as the school writes the kinds of learning."""
    def short(m):
        parts = [x.strip().lower() for x in m.group(1).split(",")]
        if not all(x in _KINDS or x in _KINDS.values() for x in parts):
            return m.group(0)
        return "(" + ", ".join(_KINDS.get(x, x) for x in parts) + ")"
    return re.sub(r"\(([a-z/ ,]+)\)\.?$", short, outcome.strip(), flags=re.I)


def _week_labels(weeks: list[int], total: int | None) -> list[str]:
    """'1', '2, 3', '4, 5' ... from how many weeks each topic takes."""
    out, at = [], 1
    for w in weeks:
        w = max(1, min(int(w or 1), 4))
        out.append(", ".join(str(at + k) for k in range(w)))
        at += w
    return out


# When each term's first week starts (the Monday of the week classes report), from the school's term
# dates; the week column shows the dates when the term is known here.
TERM_STARTS = {(2026, 1): date(2026, 2, 9), (2026, 2): date(2026, 5, 18), (2026, 3): date(2026, 9, 14)}


def scheme_year(request: str) -> int:
    """The year asked for: a year on its own ("change to 2027"), not one inside a date ("2/9/2026").
    A change comes first in the text, so the first such year wins."""
    m = re.search(r"(?<![/\-.\d])\b(20[2-4]\d)\b(?![/\-]\d)", request or "")
    return int(m.group(1)) if m else date.today().year


_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def term_start(request: str, year: int, term: str) -> date | None:
    """When week 1 of the term starts (its Monday): as the teacher says ("term starts 8th February"),
    else the school's dates, else the same week as the last year the school's dates are known."""
    from datetime import timedelta

    m = re.search(r"(?i)\b(?:starts?|begins?|opens?|starting|beginning|reporting|reports?)\s+(?:on\s+)?(?:\w+day,?\s+)?"
                  r"(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*", request or "")
    if m:
        day = date(year, _MONTHS[m.group(2).lower()], int(m.group(1)))
        return day - timedelta(days=day.weekday())
    n = int(re.sub(r"\D", "", term or "") or 0)
    if not n:
        return None
    if (year, n) in TERM_STARTS:
        return TERM_STARTS[(year, n)]
    known = sorted(y for y, t in TERM_STARTS if t == n)
    if not known:
        return None
    base = TERM_STARTS[(known[-1], n)]
    try:
        day = base.replace(year=year)
    except ValueError:
        return None
    return day - timedelta(days=day.weekday())


def first_week(request: str) -> int:
    """'from week 3', 'starting week 3': the scheme starts there; otherwise week 1."""
    m = re.search(r"(?i)\b(?:from|starting(?:\s+from)?|start(?:ing)?\s+at|beginning)\s+week\s*(\d{1,2})\b", request or "")
    return int(m.group(1)) if m and 1 <= int(m.group(1)) <= 20 else 1


def _week_cell(start: int, count: int, begin: date | None) -> str:
    """'*Week 3*<br>2/23/2026<br>TO<br>2/27/2026', as the school writes the week."""
    from datetime import timedelta

    end = start + max(1, min(count, 4)) - 1
    label = f"*Week {start}*" if end == start else f"*Weeks {start} - {end}*"
    if begin is None:
        return label
    a = begin + timedelta(weeks=start - 1)
    b = begin + timedelta(weeks=end - 1, days=4)
    return f"{label}<br>{a.month}/{a.day}/{a.year}<br>TO<br>{b.month}/{b.day}/{b.year}"


_TOPIC_KEYS = ("topic", "periods", "weeks", "outcomes", "resources", "methods")


def scheme_md(d: dict, fixed: dict, partial: bool = False) -> str:
    """The scheme as Markdown in the school's layout (or the teacher's own): the subject, term and year
    above one table, a row per topic. With `partial`, only the topics already written (see lesson_md)."""
    v = lambda k: cell(fixed.get(k) or d.get(k))  # noqa: E731
    out = [f"# {school_heading('SCHEME OF WORK')}"]
    layout = fixed.get("layout") or plan_layout.default("scheme_of_work")
    columns = layout["columns"]
    filled = [c for c in columns if c.get("key") == "custom" and c.get("fill")]
    keys = (*_TOPIC_KEYS, *[f"extra_{i}" for i in range(1, len(filled) + 1)])
    items = [t for t in (d.get("topics") or []) if isinstance(t, dict) and t.get("topic")
             and (not partial or all(k in t for k in keys))]
    if not items:
        return "\n".join(out)
    term = v("term")
    term_word = TERM_WORDS.get(re.sub(r"\D", "", term), term.upper())
    year = fixed.get("year") or date.today().year
    by_topic: dict = fixed.get("by_topic") or {}
    gap = "\u00a0" * 6
    out += [
        "",
        f"**Name of teacher:** {v('teacher')} · **Class:** {v('class_name')}",
        "",
        f"**Subject:** {v('subject').upper()} · **Term:** {term_word}{gap}**YEAR:** {year}",
        "",
        "| " + " | ".join(cell(c["name"]) for c in columns) + " |",
        "|" + "---|" * len(columns),
    ]
    week = fixed.get("first_week") or 1
    subject = v("subject")
    for t in items:
        name = cell(t.get("topic"))
        cur = by_topic.get(name)
        comp = cell(cur.competence) if cur is not None else whole(t.get("competency"))
        if comp and comp[0].islower():  # curriculum competences: "understand and use ..." or "appreciates ..."
            verb = comp.split()[0]
            comp = (f"The learner {comp}" if verb.endswith("s") and not verb.endswith("ss")
                    else f"The learner should be able to {comp}")
        comp = comp.rstrip(".") + "." if comp else ""
        periods = int(t.get("periods") or 0) if str(t.get("periods") or "").isdigit() else 0
        weeks = int(t.get("weeks") or 1) if str(t.get("weeks") or "").isdigit() else 1
        outcomes = []
        for o in t.get("outcomes") or []:
            o = _kinds(whole(o if isinstance(o, str) else (o or {}).get("outcome")))
            o = re.sub(r"(?i)^(the learner should be able to[;:,]?\s*|-\s*)", "", o).strip()
            if o and o.lower() not in {x.lower() for x in outcomes}:
                outcomes.append(o[:1].lower() + o[1:])
        own_methods, own_resources = layout.get("methods") or [], layout.get("resources") or []
        methods = own_methods or [whole(x) for x in t.get("methods") or [] if isinstance(x, str) and x.strip()]
        resources = own_resources or [whole(x) for x in t.get("resources") or [] if isinstance(x, str) and x.strip()]
        fill = {
            "week": _week_cell(week, weeks, fixed.get("term_start")),
            "period": str(periods or ""),
            "topic": nice(name),
            "competency": comp,
            "outcome": ("The learner should be able to;<br>" + "<br>".join(f"- {o}" for o in outcomes)) if outcomes else "",
            "resources": "<br>".join(f"-{cell(x)}" for x in resources),
            "methods": ("Learner centered method through the following techniques:<br>"
                        + "<br>".join(f"• {cell(x)}" for x in methods)) if methods else "",
            "reference": "<br>".join(lesson_reference_list(subject)),
        }
        week += max(1, min(weeks, 4))
        row, n = [], 0
        for c in columns:
            if c.get("key") == "custom":
                n += c.get("fill", False)
                row.append(re.sub(rf"(?i)^\W*{re.escape(cell(c['name']))}\s*:\s*", "", whole(t.get(f"extra_{n}")))
                           if c.get("fill") else "")
            else:
                row.append(fill.get(c["key"], ""))
        out.append("| " + " | ".join(row) + " |")
    return "\n".join(out)


def lesson_reference_list(subject: str) -> list[str]:
    return ["NCDC Learners' book", "NCDC Teachers' guide", *([f"{subject} syllabus"] if subject else [])]


# ------------------------------------------------------------ making one
def plan_llm(llm):
    """Plans are written by the larger model when one is set (LLM_PLANS_URL): a small model
    repeats itself in long documents. Otherwise the live model writes them."""
    s = get_settings()
    if not (s.llm_plans_url or s.llm_plans_model):
        return llm
    from ..llm import OpenAICompatibleLLM

    return OpenAICompatibleLLM(s.llm_plans_url or s.llm_base_url, s.llm_plans_model or s.llm_model_name, 900.0, s.llm_max_tokens)


def partial_json(text: str) -> dict | None:
    """The part of an unfinished JSON answer that is complete: everything up to the last
    closed object or list, with the brackets still open closed."""
    stack: list[str] = []
    in_str = esc = False
    cut, cut_stack = None, []
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if stack:
                stack.pop()
            cut, cut_stack = i + 1, list(stack)
    if cut is None:
        return None
    try:
        data = json.loads(text[:cut] + "".join(reversed(cut_stack)))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def make_stream(llm, db: Session, user: User, what: str, request: str):
    """Writes an NCDC lesson plan or scheme of work as the model fills it in: yields Markdown
    text to add, part by part (each week, each skill, each lesson phase). If the finished plan
    differs from what was shown (phase minutes fitted to the lesson's length), the last item is
    {"replace": the whole finished Markdown}. Staff only."""
    if user.role not in STAFF:
        raise PermissionError(refusal(user, what))
    llm = plan_llm(llm)
    from ..llm import ChatMessage, LLMUnavailable, strip_thinking
    from ..prompts import system_prompt

    if what == "scheme_of_work":
        extra, fixed, schema = scheme_context(db, user, request)
        prompt, tokens = SCHEME_PROMPT + extra, 4500
        render = lambda d, partial=False: scheme_md(d, fixed, partial)  # noqa: E731
    else:
        extra, fixed = lesson_context(db, user, request)
        schema, tokens = lesson_schema([e["name"] for e in fixed["layout"].get("extra", []) if e.get("fill")]), 2500
        prompt = LESSON_PROMPT.replace("{minutes}", str(details(request)["minutes"])) + extra
        render = lambda d, partial=False: lesson_md(d, fixed, request, partial)  # noqa: E731
    messages = [ChatMessage("system", f"{system_prompt(user)}\n\n{prompt}"), ChatMessage("user", request)]

    sent = render({}, True)
    yield sent
    buf = ""
    async for piece in llm.stream_json(messages, schema, max_tokens=tokens, timeout=600):
        buf += piece
        if "}" not in piece and "]" not in piece:
            continue  # nothing new can be complete
        d = partial_json(buf)
        if d is None:
            continue
        text = render(d, True)
        if len(text) > len(sent) and text.startswith(sent):
            yield text[len(sent):]
            sent = text
    try:
        data = json.loads(strip_thinking(buf))
    except ValueError:
        # Cut off (a cell that never ended): ask once more, all at once.
        data = await llm.complete_json(messages, schema, max_tokens=tokens, timeout=600)
        if not isinstance(data, dict):
            raise LLMUnavailable("The model returned an unreadable answer")
    final = render(data)
    if final.startswith(sent):
        if len(final) > len(sent):
            yield final[len(sent):]
    else:
        yield {"replace": final}


async def make(llm, db: Session, user: User, what: str, request: str) -> str:
    """The finished Markdown of an NCDC lesson plan or scheme of work. Staff only."""
    text = ""
    async for piece in make_stream(llm, db, user, what, request):
        text = piece["replace"] if isinstance(piece, dict) else text + piece
    return text
