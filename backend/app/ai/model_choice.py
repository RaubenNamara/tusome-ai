"""The models people can choose under the message box.

Locally one llama-server runs as a router (start.ps1, models/presets.ini): it knows every model by
name and loads the one a request asks for. Each choice here names one of those models; an admin
can point a choice at another server (base_url), such as a GPU machine later.
"""

from __future__ import annotations

import time

import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..llm import OpenAICompatibleLLM, get_llm
from ..models import AiModel

# The first time the table is empty. Names and descriptions can be changed on the dashboard.
DEFAULTS = [
    dict(key="swift", name="Tusome Swift", model="tusome-swift", sort=1, is_default=True,
         description="Fastest replies, for everyday questions (recommended)"),
    dict(key="classic", name="Tusome Classic", model="tusome-classic", sort=2,
         description="Fuller answers, a little slower"),
    dict(key="scholar", name="Tusome Scholar", model="tusome-scholar", sort=3,
         description="The most careful answers, but slower"),
]


# Models kept from students. Empty since 2026-12-16: the school wants Scholar for everyone (it is
# slower, but the fair queue in fair.py keeps the shared server moving). Put "scholar" back to hide it.
STAFF_ONLY: set[str] = set()


def allowed(m: AiModel, user=None) -> bool:
    return m.enabled and not (user is not None and user.role == "student" and m.key in STAFF_ONLY)


def seed(db: Session) -> None:
    if db.scalar(select(AiModel.key).limit(1)) is None:
        for d in DEFAULTS:
            db.add(AiModel(**d))
        db.commit()


def all_models(db: Session) -> list[AiModel]:
    return list(db.scalars(select(AiModel).order_by(AiModel.sort, AiModel.name)))


def default_model(db: Session, user=None) -> AiModel | None:
    rows = [m for m in all_models(db) if allowed(m, user)]
    return next((m for m in rows if m.is_default), rows[0] if rows else None)


def choose(db: Session, key: str | None, user=None) -> AiModel | None:
    """The model a person picked, or the default when the pick is unknown, switched off or not
    theirs to use (Scholar for a student)."""
    if key:
        m = db.get(AiModel, key)
        if m is not None and allowed(m, user):
            return m
    return default_model(db, user)


def make_default(db: Session, key: str) -> None:
    db.execute(update(AiModel).values(is_default=False))
    db.execute(update(AiModel).where(AiModel.key == key).values(is_default=True, enabled=True))


_clients: dict[tuple[str, str], OpenAICompatibleLLM] = {}


def llm_for(choice: AiModel | None):
    """The language engine for a choice. Tests (a fake engine) and setups without a model list use
    the one engine everything else uses."""
    base = get_llm()
    if choice is None or not isinstance(base, OpenAICompatibleLLM):
        return base
    s = get_settings()
    if not choice.base_url and choice.model == base.model:
        return base
    url = (choice.base_url or s.llm_base_url).rstrip("/")
    k = (url, choice.model)
    if k not in _clients:
        _clients[k] = OpenAICompatibleLLM(url, choice.model, s.llm_timeout_seconds, s.llm_max_tokens)
    return _clients[k]


def named(model: str):
    """A model of the same server that people never choose (tusome-eyes)."""
    return llm_for(AiModel(key=model, model=model, base_url=None))


_STATUS: dict[str, tuple[float, dict]] = {}


def server_models(base_url: str) -> dict[str, str]:
    """{model name: "loaded" | "unloaded" | ...} as the server reports it, cached for 10 seconds.
    Empty when the server is not answering."""
    hit = _STATUS.get(base_url)
    if hit and time.monotonic() - hit[0] < 10:
        return hit[1]
    found: dict[str, str] = {}
    try:
        r = httpx.get(f"{base_url.rstrip('/')}/v1/models", timeout=2)
        r.raise_for_status()
        for d in r.json().get("data") or []:
            state = (d.get("status") or {}).get("value", "loaded")  # a single-model server: always loaded
            for name in [d.get("id"), *(d.get("aliases") or [])]:
                if name:
                    found[name] = state
    except (httpx.HTTPError, ValueError):
        pass
    _STATUS[base_url] = (time.monotonic(), found)
    return found


def describe(m: AiModel, check: bool = True) -> dict:
    out = {"key": m.key, "name": m.name, "description": m.description, "default": m.is_default}
    if check:
        names = server_models(m.base_url or get_settings().llm_base_url)
        out["available"] = m.model in names
        out["loaded"] = names.get(m.model) == "loaded"
    return out
