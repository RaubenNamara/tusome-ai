"""Local names read the local way.

The voices are English, so "Nassimbwa", "Wabwire" or "Ssemwanga" come out with English vowels
("wab-wyre"). Ugandan languages (Luganda, Runyankole, Lusoga...) are written as they sound: every
vowel is pure (a = "ah", e = "eh", i = "ee", o = "oh", u = "oo") and words are made of syllables that
end in a vowel. So a local name is respelled for the voice syllable by syllable: "Wabwire" becomes
"Wah-bwee-reh", "Ssemwanga" "Seh-mwahn-gah". Only the sound changes; the text shown stays as written.

Which words: names from the school's staff page, and other capitalised words that look like a
local word (end in a vowel, only letters those languages use, not a common English word). Admins
can correct any name on the Pronunciation tab; their list is applied first and wins.
"""

import json
import re
import threading
import time

VERSION = "ln1"  # part of the voice cache key: changing these rules makes new audio

_VOWEL = {"a": "ah", "e": "eh", "i": "ee", "o": "oh", "u": "oo"}
_SYLLABLE = re.compile(r"[^aeiou]*[aeiou]+")
_LOCAL_SHAPE = re.compile(r"^[abcdefgijklmnoprstuvwyz']+$")  # no h, q, x (staff names may have h)
_ENGLISH_ONLY = re.compile(r"th|ph|sh|ck|qu|x|q|ee|oo|ea|ou|ai|ie|ay|ey|oy|ce|ci|wr|kn|gh")

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "names": set(), "english": None}


def _english() -> dict[str, int]:
    """English words by how common they are (wordninja's list, 126k words)."""
    if _cache["english"] is None:
        try:
            import wordninja

            cost = wordninja.DEFAULT_LANGUAGE_MODEL._wordcost
            _cache["english"] = {w: i for i, w in enumerate(sorted(cost, key=cost.get))}
        except Exception:
            _cache["english"] = {}
    return _cache["english"]


def staff_names() -> set[str]:
    """Every word of every staff name on the school's website (lower case), refreshed each minute."""
    with _lock:
        if time.monotonic() - _cache["at"] < 60:
            return _cache["names"]
    names: set[str] = set()
    try:
        from sqlalchemy import select

        from ..db import new_session
        from ..models import SchoolFact
        from .school_info import STAFF_DATA

        with new_session() as db:
            raw = db.scalar(select(SchoolFact.text).where(SchoolFact.kind == STAFF_DATA))
        for group in (json.loads(raw) if raw else {}).values():
            for person in group:
                for w in re.findall(r"[A-Za-z']+", person.get("name", "")):
                    names.add(w.lower())
    except Exception:
        pass
    with _lock:
        _cache.update(at=time.monotonic(), names=names)
    return names


def respell(word: str) -> str:
    """'Nassimbwa' -> 'Nah-seem-bwah': syllables an English voice says the local way."""
    w = word.lower().replace("ng'", "ŋ")
    parts = _SYLLABLE.findall(w)
    tail = w[len("".join(parts)):]  # a final consonant, rare
    out: list[str] = []
    for i, p in enumerate(parts):
        m = re.match(r"([^aeiou]*)([aeiou]+)$", p)
        onset, vowels = m.group(1), m.group(2)
        # a nasal before another consonant in the middle of a word ends the syllable before it:
        # "Ssemwanga" -> "seh-mwahn-gah", "Kinobe" stays "kee-noh-beh"
        if i and len(onset) > 1 and onset[0] in "mnŋ" and onset[1] not in "wy'":
            out[-1] += "n" if onset[0] == "ŋ" else onset[0]
            onset = onset[1:]
        # other two-consonant meetings split the same way ("Abdul" -> "ahb-dool"), but not a
        # doubled one ("ss"), nor a consonant with w, y or h ("bw", "ny", "dh")
        elif i and len(onset) > 1 and onset[1] not in "wyh'" and onset[0] != onset[1]:
            out[-1] += onset[0]
            onset = onset[1:]
        onset = (onset.replace("ŋ", "ng").replace("ch", "c").replace("c", "ch").replace("ky", "ch").replace("gy", "j")
                 .replace("'", ""))
        onset = re.sub(r"([bdfgjklmnprstvz])\1", r"\1", onset)  # "ss", "kk", "bb": one sound for the voice
        # "aa" is one long vowel; "ia" or "ai" are two, said apart ("Abiria" -> "ah-bee-ree-ah")
        sound = _VOWEL[vowels[0]] if len(set(vowels)) == 1 else "-".join(_VOWEL[v] for v in vowels)
        if sound == "ee" and onset.endswith("y"):
            onset = onset[:-1] or onset
        out.append(onset + sound)
    if tail:
        out[-1] += tail.replace("ŋ", "ng")
    said = "-".join(out) or word
    return said[:1].upper() + said[1:] if word[:1].isupper() else said


def is_local(word: str, names: set[str] | None = None) -> bool:
    low = word.lower()
    if len(low) < 3 or not low.isascii():
        return False
    rank = _english().get(low.replace("'", ""))
    if low in (names if names is not None else staff_names()):
        # a staff name, unless it is also an English name or word ("Joseph", "Grace", "Justine"):
        # those are said the English way. Local names end in a vowel (or "ng": "Ogwang").
        if re.search(r"ck|ph|qu|q|x|ine$|line$", low):  # English names spelled the local way ("Jackline")
            return False
        return (rank is None or rank > 40000) and bool(re.fullmatch(r"[a-z']+", low)) \
            and (low[-1] in "aeiou" or low.endswith("ng"))
    if not word[:1].isupper() or rank is not None and rank < 20000:
        return False
    return bool(_LOCAL_SHAPE.match(low)) and low[-1] in "aeiou" and not _ENGLISH_ONLY.search(low) \
        and bool(re.search(r"[aeiou][^aeiou]{0,2}[aeiou]", low))


def apply(text: str) -> str:
    """The sentence with its local names respelled for the voice."""
    names = staff_names()
    return re.sub(r"(?<![\w-])[A-Za-z][a-z']+(?![\w-])|(?<![\w-])[A-Z]{3,}(?![\w-])",
                  lambda m: respell(m.group()) if is_local(m.group() if not m.group().isupper() else m.group().title(), names)
                  else m.group(), text)
