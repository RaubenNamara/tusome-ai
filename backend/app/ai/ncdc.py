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
_PLAN = r"(lesson[\s-]*plans?|schemes?[\s-]*of[\s-]*works?)"
PLAN_REQUEST = re.compile(rf"\b{_MAKE}\b.{{0,60}}\b{_PLAN}\b|\b{_PLAN}\b.{{0,40}}\b(for|on|about)\b", re.I)


def wants(text: str) -> str | None:
    """'lesson_plan' or 'scheme_of_work' when the text asks for one to be made."""
    if not PLAN_REQUEST.search(text):
        return None
    return "scheme_of_work" if re.search(r"schemes?[\s-]*of[\s-]*works?", text, re.I) else "lesson_plan"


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
    for pattern, cs, name in SUBJECTS:
        if re.search(pattern, text, re.I):
            codes, subject = cs, name
            break
    cls = re.search(r"\b(?:s(?:enior)?\.?\s?)([1-6])\s?([a-z]{0,2})\b", text, re.I)
    level = f"S.{cls.group(1)}" if cls else None
    name = f"S.{cls.group(1)}{cls.group(2).upper()}" if cls else None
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


def references(level: str | None, subject: str | None) -> str:
    return " ".join(f"NCDC {stage_of(level)} {subject or ''} Syllabus, Learner's Textbook, Teacher's Guide.".split())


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
    elif m := re.search(r"\b(\d{1,3})\s*(?:pupils|learners|students)\b", request, re.I):
        out["pupils"] = m.group(1)
    return out


def split_minutes(asked: list[int], total: int) -> list[int]:
    """Phase times that add up to the lesson's duration, in whole 5 minutes where possible."""
    asked = [max(1, int(m or 1)) for m in asked]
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


def _named(items, key: str, choices: list[str]) -> list[tuple[str, str]]:
    seen, out = set(), []
    for it in items or []:
        name = it.get(key) if isinstance(it, dict) else None
        if name in choices and name not in seen:
            seen.add(name)
            out.append((name, whole(it.get("how"))))
    return out


# ------------------------------------------------------------ lesson plan
def lesson_schema() -> dict:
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
        },
        "required": ["subject", "class_name", "term", "theme", "topic", "competency", "generic_skills", "values", "cross_cutting_issue",
                     "key_learning_outcomes", "prerequisite_knowledge", "learning_materials", "phases",
                     "assessment"],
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
    "- assessment: one sentence each for observation, conversation and product."
)


def lesson_context(db: Session, user: User, request: str) -> tuple[str, dict]:
    """Extra prompt text from the curriculum, and the details code fills in itself."""
    req = read_request(request)
    fixed: dict = {"teacher": cell(user.full_name), "subject": req.subject, "class_name": req.class_name,
                   "term": req.term, "level": req.class_level}
    row = best_topic(topics(db, req), request)
    if row is None and req.subject_codes and req.class_level:
        row = best_topic(topics(db, Request(req.subject_codes, None, req.class_level, None, None, None)), request)
    if row is None:
        return "", fixed
    fixed.update(theme=nice(row.theme), topic=nice(row.topic), term=fixed["term"] or row.term)
    comp = cell(row.competence)
    if comp:
        fixed["competency"] = f"The learner should be able to {comp[0].lower() + comp[1:]}".rstrip(".") + "."
    extra = (f"\n\nFrom the NCDC curriculum for {req.subject} {req.class_level}: theme '{fixed['theme']}', topic "
             f"'{fixed['topic']}', competency: {comp or 'not given'}. Plan the lesson for this topic and competency.")
    return extra, fixed


def lesson_md(d: dict, fixed: dict, request: str, partial: bool = False) -> str:
    """The lesson plan as Markdown. With `partial` (while the model is still writing) only the
    parts already finished are written, and each call's text starts with the previous call's,
    so the plan can be shown as it is written."""
    v = lambda k: cell(fixed.get(k) or d.get(k))  # noqa: E731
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
        f"| Topic: | **{v('topic')}** | Competency: | {v('competency')} |",
    ]
    lists = [
        ("generic_skills", "### Generic Skill(s)", "skill", GENERIC_SKILLS, lambda n, h: f"- **{n}:** {h}"),
        ("values", "### Value(s)", "value", VALUES, lambda n, h: f"- **{n}:** {h}"),
        ("cross_cutting_issue", "### Cross-cutting Issue(s)", "issue", CROSS_CUTTING, lambda n, h: f"- **{n}:** {h}"),
        ("key_learning_outcomes", "### Key Learning Outcome(s)", "outcome", KEY_OUTCOMES,
         lambda n, h: f"- **{n}** {h[:1].lower() + h[1:] if h else ''}".rstrip()),
    ]
    for key, title, name, choices, line in lists:
        if partial and key not in d:
            return "\n".join(out)
        out += ["", title, *[line(n, h) for n, h in _named(d.get(key), name, choices)]]
    if partial and "phases" not in d:  # these short texts come just before the phases
        return "\n".join(out)
    out += [
        "",
        "**Pre-Requisite Knowledge: Learners already have knowledge of:** "
        + re.sub(r"(?i)^(learners (already )?(have|know)( knowledge of)?:?\s*)", "", whole(d.get("prerequisite_knowledge"))),
        "",
        f"**Learning Materials:** {whole(d.get('learning_materials'))}",
        "",
        f"**References:** {references(fixed.get('level'), v('subject'))}",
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
        teacher = whole(p.get("teacher_activity"), 450)
        out.append(f"| {m} min | {f'**{stage}:** ' if stage else ''}{teacher} | {whole(p.get('learners_activity'), 450)} |")
    if partial and "assessment" not in d:
        return "\n".join(out)
    a = d.get("assessment") or {}
    out += [
        "",
        "### Sample Assessment Strategy (Triangulation)",
        f"- **Observation:** {whole(a.get('observation'))}",
        f"- **Conversation:** {whole(a.get('conversation'))}",
        f"- **Product:** {whole(a.get('product'))}",
        "",
        f"**Teacher Self-Assessment:** {SELF_ASSESSMENT}",
    ]
    return "\n".join(out)


# ------------------------------------------------------------ scheme of work
SCHEME_COLUMNS = ["Week", "Theme", "Topic", "Sub-topic", "Competency", "Learning outcomes",
                  "Suggested learning activities", "Generic skills and values", "Learning materials",
                  "Assessment", "References", "Remarks"]

SCHEME_PROMPT = (
    "Plan an NCDC (Uganda) competence-based scheme of work: one row per teaching week, in teaching order. Keep "
    "each cell short (under 20 words). sub_topic is a short name (2 to 6 words) for the part of the topic taught "
    "that week, different each week. learning_outcomes say what learners "
    "will know, understand or be able to do. activities are learner-centred (discovery, explanation, analysis, "
    "application). skills_values name the NCDC generic skills and values used, chosen from: "
    + "; ".join(GENERIC_SKILLS + VALUES) + ". materials list the apparatus, objects and books used. assessment names how the teacher checks learning (observation, conversation or product)."
)


def scheme_schema(topic_names: list[str] | None, weeks: int | None) -> dict:
    row = {"type": "object", "properties": {
        "topic": {"type": "string", "enum": topic_names} if topic_names else _SHORT,
        "sub_topic": _SHORT, "learning_outcomes": _TEXT, "activities": _TEXT, "skills_values": _TEXT,
        "materials": _TEXT, "assessment": _TEXT,
    }, "required": ["topic", "sub_topic", "learning_outcomes", "activities", "skills_values", "materials", "assessment"]}
    if not topic_names:  # no curriculum to take them from: the model names them
        row["properties"] |= {"theme": _SHORT, "competency": _TEXT}
        row["required"] = ["theme", "topic", "competency"] + row["required"][1:]
    n = weeks or 12
    return {"type": "object", "properties": {
        "subject": _SHORT, "class_name": _SHORT, "term": _SHORT,
        "rows": {"type": "array", "minItems": n, "maxItems": n, "items": row},
    }, "required": ["subject", "class_name", "term", "rows"]}


def scheme_context(db: Session, user: User, request: str) -> tuple[str, dict, dict]:
    req = read_request(request)
    rows = topics(db, req)
    fixed = {"teacher": cell(user.full_name), "subject": req.subject, "class_name": req.class_name,
             "term": req.term, "level": req.class_level, "n": req.weeks or 12, "by_topic": {}}
    if not rows:
        return "", fixed, scheme_schema(None, req.weeks)
    by_topic = {nice(r.topic): r for r in rows}
    fixed["by_topic"] = by_topic
    listing = "\n".join(f"- {name} (theme: {nice(r.theme)}; competency: {cell(r.competence)})" for name, r in by_topic.items())
    extra = (f"\n\nThe NCDC curriculum topics for {req.subject} {req.class_level}"
             f"{' ' + req.term if req.term else ''}, in order:\n{listing}\nCover these topics in this order, spread "
             "over the weeks; a topic may take several weeks, each with its own sub-topic.")
    return extra, fixed, scheme_schema(list(by_topic), req.weeks)


def scheme_md(d: dict, fixed: dict, partial: bool = False) -> str:
    """The scheme as Markdown; with `partial`, only the weeks already written (see lesson_md)."""
    v = lambda k: cell(fixed.get(k) or d.get(k))  # noqa: E731
    ref = references(fixed.get("level"), v("subject"))
    out = [f"# {school_heading('SCHEME OF WORK')}"]
    if partial and not d.get("rows"):
        return "\n".join(out)
    out += [
        "",
        f"| Subject: | {v('subject')} | Class: | {v('class_name')} |",
        "|---|---|---|---|",
        f"| Teacher: | {v('teacher')} | Term: | {v('term')} |",
        f"| Year: | {date.today().year} | Number of weeks: | {fixed.get('n') or len(d.get('rows') or [])} |",
        "",
        "## Scheme of work",
        "",
        "| " + " | ".join(SCHEME_COLUMNS) + " |",
        "|" + "---|" * len(SCHEME_COLUMNS),
    ]
    by_topic: dict = fixed.get("by_topic") or {}
    for i, r in enumerate(d.get("rows") or [], start=1):
        topic = cell(r.get("topic"))
        cur = by_topic.get(topic)
        theme = nice(cur.theme) if cur is not None else cell(r.get("theme"))
        comp = cell(cur.competence) if cur is not None else cell(r.get("competency"))
        cells = [str(i), theme, topic, cell(r.get("sub_topic")), comp, cell(r.get("learning_outcomes")),
                 cell(r.get("activities")), cell(r.get("skills_values")), cell(r.get("materials")),
                 cell(r.get("assessment")), ref, ""]
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


# ------------------------------------------------------------ making one
def plan_llm(llm):
    """Plans are written by the larger model when one is set (LLM_PLANS_URL): a small model
    repeats itself in long documents. Otherwise the live model writes them."""
    s = get_settings()
    if not s.llm_plans_url:
        return llm
    from ..llm import OpenAICompatibleLLM

    return OpenAICompatibleLLM(s.llm_plans_url, s.llm_model_name, 900.0, s.llm_max_tokens)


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
        schema, tokens = lesson_schema(), 2500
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
