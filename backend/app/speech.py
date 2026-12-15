"""Voice engine: text to speech with a start/end time for every sentence.

Each sentence is synthesised on its own and its audio length measured, so
the timings are exact for any voice. Audio is cached on disk by an HMAC of
text + voice: the same paragraph is only synthesised once, and file names
cannot be guessed.
"""

import hashlib
import hmac
import json
import re
import threading
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

from .ai.mathspeech import display as math_display
from .ai.mathspeech import speakable
from .ai import pronounce
from .config import BACKEND_DIR, get_settings

VOICE_DIR = BACKEND_DIR.parent / "voices"
CACHE_DIR = BACKEND_DIR / "storage" / "speech"

VOICES = {
    "female_uk": ("en_GB-alba-medium", "Female (UK)"),
    "male_uk": ("en_GB-alan-medium", "Male (UK)"),
    "female_us": ("en_US-amy-medium", "Female (US)"),
    "male_us": ("en_US-ryan-medium", "Male (US)"),
}
DEFAULT_VOICE = "female_uk"
# Teaching pace: Piper's default (1.0) is quick for learners, so every
# voice is slowed; ryan speaks fastest and gets slowed most.
LENGTH_SCALE = {"female_uk": 1.2, "male_uk": 1.2, "female_us": 1.2, "male_us": 1.3}
PAUSE_SECONDS = 0.6  # silence between sentences, time to take each one in
STYLE = "pace2-math1"  # part of the cache key: changing pace or maths reading re-generates audio
MAX_CHARS = 6000

_loaded: dict[str, object] = {}
_locks: dict[str, threading.Lock] = {k: threading.Lock() for k in VOICES}
_load_lock = threading.Lock()

# Words after which a full stop does not end a sentence.
_ABBREV = {"e.g", "i.e", "etc", "mr", "mrs", "ms", "dr", "prof", "fig", "no", "vs", "approx", "st"}


@dataclass
class Sentence:
    text: str
    start: float
    end: float


def clean_for_speech(text: str) -> str:
    """Strip Markdown so the voice does not read symbols aloud."""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"\1", t)
    t = re.sub(r"(?<!\*)\*([^*\n]+)\*", r"\1", t)
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)
    t = re.sub(r"^\s*[-*•]\s+", "", t, flags=re.M)
    # LaTeX ($\frac{2}{3}$) shown as plain maths (2/3); words are made at synthesis.
    return math_display(t)


def split_sentences(text: str) -> list[str]:
    """Split into sentences; line breaks (list items, headings) also end one."""
    out: list[str] = []
    for block in re.split(r"\n+", clean_for_speech(text)):
        block = " ".join(block.split())
        if not block:
            continue
        start = 0
        for m in re.finditer(r"[.!?]+[\"')\]]*(?=\s+|$)", block):
            end = m.end()
            before = block[start:m.start()].split()
            last = before[-1].lower().rstrip(".") if before else ""
            # Keep "e.g." and "3.5" together; a single capital letter is an initial.
            if last in _ABBREV or (len(last) == 1 and last.isalpha() and m.group() == "."):
                continue
            # "1." or "a)" opening a list item is a number, not a sentence end.
            if len(before) == 1 and start == 0 and m.group() == "." and last.isdigit():
                continue
            piece = block[start:end].strip()
            if piece:
                out.append(piece)
            start = end
        rest = block[start:].strip()
        if rest:
            out.append(rest)
    return out


def _voice(key: str):
    with _load_lock:
        if key not in _loaded:
            try:
                from piper_tts import PiperVoice  # type: ignore
            except ImportError:
                from piper import PiperVoice  # type: ignore
            name = VOICES[key][0]
            _loaded[key] = PiperVoice.load(str(VOICE_DIR / f"{name}.onnx"))
        return _loaded[key]


def _key(text: str, voice: str, said: str = "") -> str:
    # `said` is the pronunciation list's stamp: changing the list makes new audio
    secret = get_settings().jwt_secret.encode()
    return hmac.new(secret, f"{STYLE}{said}\n{voice}\n{text}".encode(), hashlib.sha256).hexdigest()[:40]


def audio_path(key: str) -> Path | None:
    if not re.fullmatch(r"[0-9a-f]{40}", key):
        return None
    p = CACHE_DIR / f"{key}.wav"
    return p if p.exists() else None


def synthesize(text: str, voice: str = DEFAULT_VOICE) -> dict:
    if voice not in VOICES:
        raise ValueError("Unknown voice")
    text = text.strip()[:MAX_CHARS]
    said_rules = pronounce.rules()[0]
    key = _key(text, voice, pronounce.stamp())
    meta = CACHE_DIR / f"{key}.json"
    if meta.exists() and (CACHE_DIR / f"{key}.wav").exists():
        return json.loads(meta.read_text(encoding="utf-8"))

    sentences = split_sentences(text)
    if not sentences:
        raise ValueError("Nothing to read")
    v = _voice(voice)
    try:
        from piper_tts import SynthesisConfig  # type: ignore
    except ImportError:
        from piper import SynthesisConfig  # type: ignore
    cfg = SynthesisConfig(length_scale=LENGTH_SCALE.get(voice, 1.2))
    rate = v.config.sample_rate
    silence = b"\x00\x00" * int(rate * PAUSE_SECONDS)
    pcm = bytearray()
    timings: list[Sentence] = []
    with _locks[voice]:
        for s in sentences:
            start = len(pcm) / 2 / rate
            # The sentence is shown as written (2/3) but read as a teacher would say it ("2 out of 3").
            # ...and with the school's own pronunciations ("ST." said "Saint").
            for chunk in v.synthesize(speakable(pronounce.voice_text(s, said_rules)), syn_config=cfg):
                pcm += chunk.audio_int16_bytes
            timings.append(Sentence(s, round(start, 3), round(len(pcm) / 2 / rate, 3)))
            pcm += silence

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_DIR / f"{key}.wav.tmp"
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(pcm))
    tmp.replace(CACHE_DIR / f"{key}.wav")
    result = {
        "audio": f"/api/speech/{key}.wav",
        "voice": voice,
        "duration": round(len(pcm) / 2 / rate, 3),
        "sentences": [asdict(t) for t in timings],
    }
    meta.write_text(json.dumps(result), encoding="utf-8")
    return result
