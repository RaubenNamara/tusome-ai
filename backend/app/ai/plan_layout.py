"""A teacher's own scheme of work and lesson plan layout.

The school's layout is the default (its S.6 physics scheme, its S.2N physics lesson plan). A teacher
changes it by asking in the chat: "add a column for assessment", "add a blank column for date
taught", "remove the remarks column", "rename learning outcome focus to content", "methodology:
discussion, group work", "add a homework section", "remove the cross-cutting issues section",
"reset my scheme layout". The change is kept for that teacher's next plans."""

import copy
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import PlanLayout, User

METHODS = ["Brainstorming", "Think-pair-share", "Demonstration", "Experimentation", "PBL", "Group work", "Discussion"]
RESOURCES = ["Internet", "Computer", "Projector", "Calculator", "Learning materials"]

# key: what fills the column. custom columns are filled by the AI (fill) or left for the teacher.
# The school's layout (its 2026 chemistry scheme): one row per topic. methods and resources empty
# means the AI writes them for each topic; a teacher's own list replaces them.
SCHEME_DEFAULT = {"columns": [
    {"key": "week", "name": "WEEK"},
    {"key": "period", "name": "PERIOD"},
    {"key": "topic", "name": "TOPIC"},
    {"key": "competency", "name": "COMPETENCY"},
    {"key": "outcome", "name": "LEARNING OUTCOMES"},
    {"key": "resources", "name": "RESOURCES"},
    {"key": "methods", "name": "METHODOLOGY"},
    {"key": "reference", "name": "REFERENCES"},
    {"key": "remarks", "name": "Remarks"},
], "methods": [], "resources": []}

# Lesson plan sections a teacher may take out, and the words that name them.
LESSON_SECTIONS = {
    "generic_skills": r"generic skills?", "values": r"values?", "cross_cutting_issue": r"cross[- ]?cutting( issues?)?",
    "key_learning_outcomes": r"(key )?learning outcomes?", "prerequisite_knowledge": r"pre[- ]?requisite( knowledge)?|prior knowledge",
    "learning_materials": r"(learning )?materials", "references": r"references?", "assessment": r"assessment( strategy)?",
    "self_assessment": r"(teacher )?self[- ]?assessment",
}
LESSON_DEFAULT = {"removed": [], "extra": []}

# Columns the teacher writes in by hand: an added column with one of these names is left blank.
_BY_HAND = re.compile(r"(?i)\b(remarks?|comments?|signature|sign|date|done|taught|evidence|reference|tick|status|notes?)\b")


def default(kind: str) -> dict:
    return copy.deepcopy(SCHEME_DEFAULT if kind == "scheme_of_work" else LESSON_DEFAULT)


def get(db: Session, user: User, kind: str) -> dict:
    row = db.scalar(select(PlanLayout).where(PlanLayout.user_id == user.id, PlanLayout.kind == kind))
    data = default(kind)
    if row is not None and isinstance(row.data, dict):
        data.update(copy.deepcopy(row.data))
    return data


def _save(db: Session, user: User, kind: str, data: dict | None) -> None:
    row = db.scalar(select(PlanLayout).where(PlanLayout.user_id == user.id, PlanLayout.kind == kind))
    if data is None:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(PlanLayout(user_id=user.id, kind=kind, data=data))
    else:
        row.data = data
        row.updated_at = datetime.now(timezone.utc)
    db.commit()


def _clean(name: str) -> str:
    name = re.sub(r"(?i)^(the|a|an|new)\s+", "", name.strip(" .'\"“”"))
    name = re.sub(r"(?i)\s+(column|section|heading|part)$", "", name)
    return name.strip(" .'\"“”")


def _find(columns: list[dict], name: str) -> int | None:
    """The column a teacher means: by its key or name, a few words are enough ('focus', 'learning outcome focus')."""
    low = _clean(name).lower()
    if not low:
        return None
    for i, c in enumerate(columns):
        if low in (c["key"], c["name"].lower()) or c["name"].lower().split(" (")[0] == low:
            return i
    for i, c in enumerate(columns):
        if low in c["name"].lower() or c["key"] in low:
            return i
    return None


def _items(text: str) -> list[str]:
    parts = [p.strip(" .") for p in re.split(r",|;|\band\b|\n", text) if p.strip(" .")]
    return [p[:1].upper() + p[1:] for p in parts][:12]


_ADD = re.compile(r"(?i)\badd\s+(?:a\s+|an\s+|another\s+|one\s+more\s+)?(?:new\s+)?(blank\s+|empty\s+)?(column|section|heading|part)\s+"
                  r"(?:for|called|named|of|on|about|with|titled)?\s*(.+?)\s*$")
_ADD2 = re.compile(r"(?i)\badd\s+(?:a\s+|an\s+|another\s+)?(?:new\s+)?(blank\s+|empty\s+)?(.+?)\s+(column|section|heading|part)\b")
_REMOVE = re.compile(r"(?i)\b(?:remove|delete|drop|take\s+out|take\s+away|no\s+need\s+for|leave\s+out|without)\s+(?:the\s+)?(.+?)\s+"
                     r"(column|section|heading|part)s?\b")
_RENAME = re.compile(r"(?i)\b(?:rename\s+(?:the\s+)?(.+?)\s+(?:column\s+|section\s+|heading\s+)?|(?:change|call)\s+(?:the\s+)?(.+?)\s+"
                     r"(?:column|section|heading)\s+)(?:to|as)\s+['\"“]?(.+?)['\"”]?\s*$")
# "add it after methodology", "move the remarks column before references", "put it next to resources"
_MOVE = re.compile(r"(?i)\b(?:move|put|place|shift|add|bring)\s+(?:it|that|this|that\s+column|this\s+column|the\s+(.+?)\s+column|the\s+(.+?))"
                   r"\s+(after|before|next\s+to|beside)\s+(?:the\s+)?(.+?)(?:\s+column)?\s*$")
_METHODS = re.compile(r"(?i)\b(?:methodology|methods?)\s*(?:should\s+be|to\s+be|are|is|:|=|to|with)\s*(.+)$")
_RESOURCES = re.compile(r"(?i)\b(?:teaching\s+and\s+learning\s+resources|resources|teaching\s+aids)\s*(?:should\s+be|to\s+be|are|is|:|=|to|with)\s*(.+)$")
_RESET = re.compile(r"(?i)\b(reset|restore|go\s+back\s+to|back\s+to|use)\b.{0,30}\b(school'?s?|default|original|standard)?\s*(layout|template|format|columns)\b")


def _parts(text: str) -> list[str]:
    """One change per part: 'remove the remarks column, add a column for assessment' is two."""
    return [x for x in re.split(r"(?<=[.!?])\s+|\n|[,;]?\s+(?:and\s+|then\s+|also\s+)*(?=(?:add|remove|delete|drop|rename|move|"
                                r"take\s+out)\b|(?:methodology|methods|resources)\s*(?::|=|are\b|is\b|should\b))", text, flags=re.I) if x and x.strip()]


def is_change(text: str) -> bool:
    return any(p.search(text) for p in (_MOVE, _ADD, _ADD2, _REMOVE, _RENAME, _METHODS, _RESOURCES, _RESET))


def _one_line(text: str) -> str:
    """A pasted heading over several lines ('EVIDENCE OF / ACHIEVEMENT / The learner is able to:') is one
    instruction; a new line starts another only when it starts with a command."""
    return re.sub(r"\s*\n+\s*(?!(?:add|remove|delete|drop|rename|move|put|methodology|methods|resources|reset)\b)", " ",
                  text.strip(), flags=re.I)


def _heading(name: str) -> str:
    """'EVIDENCE OF ACHIEVEMENT The learner is able to:' -> 'EVIDENCE OF ACHIEVEMENT (The learner is able to:)'."""
    m = re.match(r"(?i)(.+?)\s*\(?\s*(the learner .+?)\)?\s*$", name)
    if m:
        return f"{m.group(1).upper()} ({m.group(2)[:1].upper()}{m.group(2)[1:]})"
    return name.upper()


def change(db: Session, user: User, kind: str, text: str) -> str | None:
    """Applies a layout change asked for in `text` to the teacher's layout; the words saying what
    changed, or None when the text asks for no change."""
    text = _one_line(text)
    if _RESET.search(text) and re.search(r"(?i)\b(reset|restore|back|default|original|school)", text):
        _save(db, user, kind, None)
        return "Back to the school's layout."
    if kind == "scheme_of_work":
        return _scheme_change(db, user, text)
    return _lesson_change(db, user, text)


def _scheme_change(db: Session, user: User, text: str) -> str | None:
    data = get(db, user, "scheme_of_work")
    cols = data["columns"]
    said = []
    for line in _parts(text):
        if m := _MOVE.search(line):
            name = m.group(1) or m.group(2)
            k = _find(cols, name) if name else next((i for i in range(len(cols) - 1, -1, -1)
                                                     if cols[i]["key"] == "custom"), len(cols) - 1)
            target = _find(cols, m.group(4))
            if k is None or target is None or k == target:
                continue
            col = cols.pop(k)
            target = _find(cols, m.group(4))
            cols.insert(target if m.group(3).lower() == "before" else target + 1, col)
            said.append(f"moved {col['name'].split(' (')[0]} {m.group(3).lower()} {m.group(4).strip().upper()}")
        elif m := _METHODS.search(line):
            data["methods"] = _items(m.group(1))
            said.append("methodology: " + ", ".join(data["methods"]))
        elif m := _RESOURCES.search(line):
            data["resources"] = _items(m.group(1))
            said.append("resources: " + ", ".join(data["resources"]))
        elif m := _REMOVE.search(line):
            for part in re.split(r"(?i),|\band\b", m.group(1)):
                k = _find(cols, part)
                if k is not None and len(cols) > 2:
                    said.append(f"removed {cols[k]['name'].split(' (')[0]}")
                    cols.pop(k)
        elif m := _RENAME.search(line):
            k = _find(cols, m.group(1) or m.group(2))
            if k is not None:
                new = _heading(_clean(m.group(3)))
                said.append(f"{cols[k]['name'].split(' (')[0]} is now {new}")
                cols[k]["name"] = new
        elif (m := _ADD.search(line)) or (m := _ADD2.search(line)):
            blank, name = (m.group(1), m.group(3)) if m.re is _ADD else (m.group(1), m.group(2))
            name = _clean(name)
            if name and _find(cols, name) is None:
                fill = not blank and not _BY_HAND.search(name)
                at = len(cols)
                if k := re.search(r"(?i)\b(?:after|before)\s+(?:the\s+)?(.+?)(?:\s+column)?$", name):
                    target = _find(cols, k.group(1))
                    name = _clean(name[:k.start()])
                    if target is not None:
                        at = target + (1 if "after" in k.group(0).lower() else 0)
                cols.insert(at, {"key": "custom", "name": _heading(name), "fill": fill})
                said.append(f"added {_heading(name)}" + ("" if fill else " (left blank for you)"))
    if not said:
        return None
    _save(db, user, "scheme_of_work", data)
    return "; ".join(said)


def _lesson_change(db: Session, user: User, text: str) -> str | None:
    data = get(db, user, "lesson_plan")
    said = []
    for line in _parts(text):
        if m := _REMOVE.search(line):
            for key, words in LESSON_SECTIONS.items():
                if re.search(rf"(?i)\b({words})\b", m.group(1)) and key not in data["removed"]:
                    data["removed"].append(key)
                    said.append(f"removed {m.group(1).strip()}")
            for e in list(data["extra"]):
                if e["name"].lower() in m.group(1).lower():
                    data["extra"].remove(e)
                    said.append(f"removed {e['name']}")
        elif (m := _ADD.search(line)) or (m := _ADD2.search(line)):
            blank, name = (m.group(1), m.group(3)) if m.re is _ADD else (m.group(1), m.group(2))
            name = _clean(name)
            back = [k for k, w in LESSON_SECTIONS.items() if re.fullmatch(rf"(?i)({w})", name) and k in data["removed"]]
            if back:  # adding back a section taken out before
                data["removed"] = [k for k in data["removed"] if k not in back]
                said.append(f"added back {name}")
            elif name and all(e["name"].lower() != name.lower() for e in data["extra"]):
                fill = not blank and not _BY_HAND.search(name)
                data["extra"].append({"name": name[:1].upper() + name[1:], "fill": fill})
                said.append(f"added {name}" + ("" if fill else " (left blank for you)"))
    if not said:
        return None
    _save(db, user, "lesson_plan", data)
    return "; ".join(said)


def describe(data: dict, kind: str) -> str:
    if kind == "scheme_of_work":
        return "Columns: " + " | ".join(c["name"].split(" (")[0] for c in data["columns"])
    parts = []
    if data.get("removed"):
        parts.append("left out: " + ", ".join(k.replace("_", " ") for k in data["removed"]))
    if data.get("extra"):
        parts.append("added: " + ", ".join(e["name"] for e in data["extra"]))
    return "; ".join(parts) or "the school's layout"
