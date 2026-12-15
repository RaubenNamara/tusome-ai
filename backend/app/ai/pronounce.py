"""The pronunciation list: words the voice should say differently from how they are written.

"ST. MARK'S" is read "Saint Mark's", "S.4" "Senior Four", "HOD" "H O D". Admins add and change
these on the AI Dashboard (Pronunciation tab); a few for the school come ready-made. Only the
sound changes: the sentence shown and highlighted on screen stays as written.

A rule matches a whole word (never inside another word: "St" is not touched in "first"), with or
without capitals unless "match capitals" is on. Longer rules go first, so "St." wins over "St".
"""

import hashlib
import re
import threading
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Pronunciation

# Ready-made for the school; seeded once, then the admins own them (edit, switch off, delete).
DEFAULTS = [
    ("ST.", "Saint", True), ("ST", "Saint", True), ("St.", "Saint", True), ("St", "Saint", True),
    ("S.1", "Senior One", False), ("S.2", "Senior Two", False), ("S.3", "Senior Three", False),
    ("S.4", "Senior Four", False), ("S.5", "Senior Five", False), ("S.6", "Senior Six", False),
    ("P.7", "Primary Seven", False),
    ("HOD", "H O D", True), ("HODs", "H O Ds", True), ("DOS", "D O S", True), ("PRO", "P R O", True),
    ("ICT", "I C T", True), ("UNEB", "you neb", True), ("NCDC", "N C D C", True),
    ("UGX", "Uganda shillings", True), ("Shs", "shillings", False), ("Ushs", "Uganda shillings", False),
    ("SMACON", "Smacon", True), ("SMOSA", "Smosa", True),
]

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "rules": [], "stamp": ""}
RELOAD_SECONDS = 60  # other workers pick up changes within a minute; this one at once (forget())


def seed(db: Session) -> None:
    if db.scalar(select(Pronunciation.id).limit(1)) is None:
        for w, s, case in DEFAULTS:
            db.add(Pronunciation(written=w, spoken=s, match_case=case))
        db.commit()


def forget() -> None:
    with _lock:
        _cache["at"] = 0.0


def _pattern(written: str, match_case: bool) -> re.Pattern:
    # whole word: no letter or digit just before or after (a full stop after "St" is fine)
    return re.compile(rf"(?<![\w]){re.escape(written)}(?![\w])", 0 if match_case else re.IGNORECASE)


def rules() -> tuple[list[tuple[re.Pattern, str]], str]:
    """The switched-on rules, longest first, and a stamp that changes whenever they do (so saved
    audio made with old rules is not reused)."""
    with _lock:
        if time.monotonic() - _cache["at"] < RELOAD_SECONDS:
            return _cache["rules"], _cache["stamp"]
    from ..db import new_session

    try:
        with new_session() as db:
            rows = db.execute(select(Pronunciation.written, Pronunciation.spoken, Pronunciation.match_case)
                              .where(Pronunciation.enabled.is_(True))).all()
    except Exception:  # no database (some tests): no rules
        rows = []
    rows = sorted(rows, key=lambda r: (-len(r[0]), r[0]))
    compiled = [(_pattern(w, case), s) for w, s, case in rows]
    stamp = hashlib.sha256(repr(rows).encode()).hexdigest()[:12] if rows else ""
    with _lock:
        _cache.update(at=time.monotonic(), rules=compiled, stamp=stamp)
    return compiled, stamp


def voice_text(text: str, rule_list: list[tuple[re.Pattern, str]] | None = None) -> str:
    """What the voice is given for a sentence: the admins' list first, then local names."""
    text = apply(text, rule_list)
    from ..config import get_settings

    if get_settings().local_names:
        from . import local_names

        text = local_names.apply(text)
    return text


def stamp() -> str:
    from ..config import get_settings
    from . import local_names

    return rules()[1] + (local_names.VERSION if get_settings().local_names else "")


def apply(text: str, rule_list: list[tuple[re.Pattern, str]] | None = None) -> str:
    """The text as it should be said."""
    if rule_list is None:
        rule_list = rules()[0]
    for pat, spoken in rule_list:
        # "St. Mark's": the full stop after a replaced word would make the voice pause, so it goes
        # when the next word carries on the sentence
        text = pat.sub(lambda m: spoken, text)
    text = re.sub(r"\b(Saint|Senior \w+|Primary \w+)\.\s+(?=[A-Za-z0-9])", r"\1 ", text)
    return text
