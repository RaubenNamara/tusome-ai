"""Misspelt words in a question, read as the school words they were meant to be.

"scheem of work", "who teachs phyiscs", "the burser", "kiseka james": before Tusome AI decides how to
answer (a scheme of work, a staff answer, the school's facts, the library), each word that is not a
real English word is matched against the school's own words: subjects, posts, NCDC and school terms,
the curriculum's topics and the staff names on the website. Only those are corrected, and only when
the match is close, so ordinary words, maths and names of people the school does not list are left
as typed. The person's message is never changed: only how it is read.

`typo` does the opposite for training: it misspells a word or two, so the fine-tuned models also
learn to read questions typed in a hurry."""

import difflib
import random
import re
import threading
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CurriculumTopic
from . import local_names

# Words people ask Tusome AI about, besides the curriculum and the staff names.
CORE = """
scheme schemes work works lesson lessons plan plans planning teacher teachers teaches teach teaching taught
department departments head heads headteacher administrator administrators administration bursar chaplain
librarian librarians matron matrons warden wardens deputy director directors studies owner owners owns
proprietor principal patron prefect prefects secretary accountant nurse security technician technicians
timetable fees requirements uniform holiday holidays visiting visitation term terms calendar programme
examination examinations exams results circular circulars anthem motto mission vision values admission
admissions syllabus curriculum competency competencies outcomes assessment assessments activity activities
notes revision practice questions answers explain describe summarise summarize define calculate compare
distinguish discuss evaluate example examples exercise homework assignment project projects
physics chemistry biology mathematics english literature geography history kiswahili luganda french
agriculture entrepreneurship economics computer studies music fine art religious education christian islamic
divinity general paper physical sports subsidiary
school college namagoma students learners senior class stream boarding boarders scholars dormitory
library laboratory canteen clubs club games chairman board governors members
""".split()

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "school": [], "names": []}
_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")


def _vocab(db: Session | None) -> tuple[list[str], list[str]]:
    """(school words, staff name words), refreshed every 5 minutes."""
    with _lock:
        if time.time() - _cache["at"] < 300 and _cache["school"]:
            return _cache["school"], _cache["names"]
    school = set(CORE)
    if db is not None:
        try:
            for subject, theme, topic in db.execute(select(CurriculumTopic.subject, CurriculumTopic.theme,
                                                           CurriculumTopic.topic)).all():
                for part in (subject, theme, topic):
                    school.update(w.lower() for w in _WORD.findall(part or "") if len(w) >= 4)
        except Exception:
            pass
    names = {w for w in local_names.staff_names() if len(w) >= 4 and w.isalpha()} - school
    with _lock:
        _cache.update(at=time.time(), school=sorted(school), names=sorted(names))
    return _cache["school"], _cache["names"]


def _real_word(w: str) -> bool:
    rank = local_names._english().get(w)
    return rank is not None and rank < 60000


def _match(w: str, school: list[str], names: list[str]) -> str | None:
    hit = difflib.get_close_matches(w, school, n=1, cutoff=0.8)
    if hit:
        return hit[0]
    # A person's name only when it is very close ("kiseka" -> "kisekka"), so other people's names stay.
    hit = difflib.get_close_matches(w, names, n=1, cutoff=0.88)
    if hit:
        return hit[0]
    # Last, everyday English (the 30,000 commonest words), long words and very close matches only.
    if len(w) >= 6:
        hit = difflib.get_close_matches(w, _common(len(w)), n=1, cutoff=0.88)
        return hit[0] if hit else None
    return None


_common_cache: dict[int, list[str]] = {}


def _common(n: int) -> list[str]:
    """Common English words about as long as `n` (difflib only matches those anyway)."""
    if n not in _common_cache:
        words = [w for w, r in local_names._english().items() if r < 30000 and w.isalpha()]
        _common_cache[n] = [w for w in words if abs(len(w) - n) <= 2]
    return _common_cache[n]


def fix(db: Session | None, text: str) -> str:
    """The question as it was meant: misspelt school words corrected, everything else as typed."""
    if not text or "```" in text or len(text) > 2000:
        return text
    school, names = _vocab(db)
    known = set(school) | set(names)

    def one(m: re.Match) -> str:
        word = m.group(0)
        w = word.lower()
        if len(w) < 4 or "'" in w or w in known or _real_word(w):
            return word
        to = _match(w, school, names)
        if not to or to == w:
            return word
        if word.isupper() and len(word) > 1:
            return to.upper()
        return to.capitalize() if word[0].isupper() else to

    return _WORD.sub(one, text)


def typo(text: str, rng: random.Random) -> str:
    """The same question with a slip or two of the fingers, for training."""
    words = list(_WORD.finditer(text))
    long = [m for m in words if len(m.group(0)) >= 5 and m.group(0).isalpha()]
    if not long:
        return text
    out = text
    for m in sorted(rng.sample(long, min(len(long), rng.choice((1, 1, 2)))), key=lambda m: -m.start()):
        w = m.group(0)
        i = rng.randrange(1, len(w) - 1)
        kind = rng.choice(("swap", "drop", "double"))
        if kind == "swap":
            bad = w[:i] + w[i + 1] + w[i] + w[i + 2:]
        elif kind == "drop":
            bad = w[:i] + w[i + 1:]
        else:
            bad = w[:i] + w[i] + w[i:]
        out = out[:m.start()] + bad + out[m.end():]
    return out
