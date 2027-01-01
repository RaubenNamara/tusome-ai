"""Work Tusome itself asks for: drafting questions from eNotes, marking against a guide, simple
English, report comments, help-desk answers. Server to server: no person signs in here.

Every request carries X-Tusome-Service: "<unix time>.<nonce>.<hex HMAC-SHA256>" made with the secret
the two sides already share for sign-in (TUSOME_SSO_SECRET), over the method, path and body. It is
good for two minutes and works once, so a copied request is refused.

An answer can take a minute on a CPU, longer than a web request should stay open, so work is a job:
POST gives its id, GET waits up to 20 seconds for the answer. Jobs live in this process (uvicorn
runs one worker) for half an hour and are never written to the database: learners' answers pass
through here. Long work has its own single lane, so it never holds up quick answers.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import re
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import eyes, model_choice
from ..config import get_settings
from ..db import get_db
from ..llm import ChatMessage, LLMUnavailable
from ..models import AiModel, FinetuneExample

router = APIRouter(prefix="/api/service", tags=["service"])

MAX_AGE = 120
KEEP = 30 * 60
MAX_WAITING = 200
ALONE = 120  # seconds without anybody asking before waiting work is dropped
MAX_BODY = 200_000
MAX_FILE = 12_000_000

_used: dict[str, float] = {}
_jobs: dict[str, dict] = {}
_lanes: dict[str, asyncio.Lock] = {}


def sign(secret: str, method: str, path: str, body: bytes, ts: int, nonce: str) -> str:
    text = "\n".join(("tusome-service", str(ts), nonce, method, path, hashlib.sha256(body).hexdigest()))
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest()


async def from_tusome(request: Request) -> None:
    s = get_settings()
    keys = [k for k in (s.tusome_sso_secret, s.tusome_sso_secret_previous) if k and len(k) >= 32]
    if not keys:
        raise HTTPException(404, "Not found")
    m = re.fullmatch(r"(\d{10})\.([0-9a-f]{32})\.([0-9a-f]{64})", request.headers.get("x-tusome-service", ""))
    if not m:
        raise HTTPException(401, "Not signed")
    limit = MAX_FILE * 4 // 3 + 1000 if request.url.path.endswith("/read") else MAX_BODY
    if int(request.headers.get("content-length") or 0) > limit:
        raise HTTPException(413, "Too long")
    body = await request.body()
    if len(body) > limit:
        raise HTTPException(413, "Too long")
    ts, nonce, given = int(m[1]), m[2], m[3]
    if not any(hmac.compare_digest(sign(k, request.method, request.url.path, body, ts, nonce), given) for k in keys):
        raise HTTPException(401, "Bad signature")
    now = time.time()
    if abs(now - ts) > MAX_AGE:
        raise HTTPException(401, "Too old: check the clocks of both servers")
    for k in [k for k, t in _used.items() if t < now]:
        del _used[k]
    if nonce in _used:
        raise HTTPException(401, "Already used")
    _used[nonce] = now + 2 * MAX_AGE


class Turn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=40_000)


class JobIn(BaseModel):
    system: str = Field(default="", max_length=12_000)
    messages: list[Turn] = Field(min_length=1, max_length=20)
    # The answer as JSON in this shape; empty: plain text
    json_schema: dict | None = None
    max_tokens: int = Field(default=800, ge=16, le=4000)
    temperature: float = Field(default=0.3, ge=0, le=1.5)
    # careful: the larger model, for what a teacher relies on. quick: a smaller one, for a person waiting
    quality: str = Field(default="careful", pattern="^(careful|quick)$")
    # Work asked for together: asking about one piece shows that the rest is still wanted
    group: str = Field(default="", max_length=100)


def _engines(db: Session, quality: str) -> list:
    """The models to try, best first: a server may not hold the larger one."""
    rows = [db.get(AiModel, k) for k in (("scholar", "classic") if quality == "careful" else ("classic", "swift"))]
    return [model_choice.llm_for(m) for m in rows if m is not None and m.enabled] or [
        model_choice.llm_for(model_choice.default_model(db))]


async def _ask(llm, messages: list[ChatMessage], body: JobIn) -> str:
    if body.json_schema is not None:
        return json.dumps(await llm.complete_json(messages, body.json_schema, max_tokens=body.max_tokens, temperature=body.temperature), ensure_ascii=False)
    parts = [p async for p in llm.stream_chat(messages, temperature=body.temperature, max_tokens=body.max_tokens)]
    return "".join(parts).strip()


async def _run(job: dict, engines: list, body: JobIn) -> None:
    async with _lanes.setdefault(body.quality, asyncio.Lock()):
        if _left(job):
            return
        job["state"] = "working"
        messages = ([ChatMessage("system", body.system)] if body.system else []) + [
            ChatMessage(t.role, t.content) for t in body.messages]
        job["error"] = "The AI gave no answer"
        try:
            for llm in engines:
                try:
                    job["text"] = await _ask(llm, messages, body)
                    job["model"] = getattr(llm, "model", None)
                    break
                except LLMUnavailable as e:
                    job["error"] = str(e)[:200]
        finally:
            job["state"] = "done" if job["text"] else "failed"
            job["ended"] = time.time()
            job["event"].set()


async def _read(job: dict, pictures: list[bytes]) -> None:
    async with _lanes.setdefault("eyes", asyncio.Lock()):
        if _left(job):
            return
        job["state"] = "working"
        llm = model_choice.named(eyes.MODEL)
        try:
            out = []
            for p in pictures:
                parts = [x async for x in llm.stream_chat([ChatMessage("user", eyes.question(p))], temperature=0, max_tokens=900)]
                out.append("".join(parts).strip())
            job["text"] = json.dumps(out, ensure_ascii=False)
            job["model"] = getattr(llm, "model", None)
        except LLMUnavailable as e:
            job["error"] = str(e)[:200]
        finally:
            job["state"] = "done" if job["text"] else "failed"
            job["ended"] = time.time()
            job["event"].set()


def _left(job: dict) -> bool:
    """Whoever wanted this closed the page while it waited: do not make others wait for it."""
    if time.time() - job["asked"] < ALONE:
        return False
    job.update(state="failed", error="Nobody was waiting for it any more", ended=time.time())
    job["event"].set()
    return True


def _begin(quality: str, work, same: str = "", group: str = "") -> dict:
    now = time.time()
    for k in [k for k, j in _jobs.items() if j["ended"] and now - j["ended"] > KEEP]:
        del _jobs[k]
    for k, j in _jobs.items():
        if same and j["same"] == same and j["state"] != "failed":
            j.update(asked=now, group=group)
            return {"id": k}
    if sum(1 for j in _jobs.values() if not j["ended"]) >= MAX_WAITING:
        raise HTTPException(429, "Too much is waiting. Try again in a few minutes.")
    jid = secrets.token_hex(16)
    job = {"state": "waiting", "text": None, "error": None, "ended": None, "started": now, "quality": quality,
           "model": None, "same": same, "group": group, "asked": now, "event": asyncio.Event()}
    _jobs[jid] = job
    job["task"] = asyncio.create_task(work(job))
    return {"id": jid}


@router.post("/jobs", status_code=202, dependencies=[Depends(from_tusome)])
async def start(body: JobIn, db: Session = Depends(get_db)):
    engines = _engines(db, body.quality)
    # at temperature 0 the same question has one answer: asked again (a marker who came back for the
    # rest of a script), it is the same work, not more of it
    same = hashlib.sha256(body.model_dump_json(exclude={"group"}).encode()).hexdigest() if body.temperature == 0 else ""
    return _begin(body.quality, lambda job: _run(job, engines, body), same, body.group)


class ReadIn(BaseModel):
    file: str = Field(min_length=100)  # base64
    group: str = Field(default="", max_length=100)


@router.post("/read", status_code=202, dependencies=[Depends(from_tusome)])
async def read(body: ReadIn):
    """A photo or PDF of written work: the job's text is a JSON list, the words on each page."""
    try:
        pictures, n = await asyncio.to_thread(lambda: eyes.pages(base64.b64decode(body.file, validate=True)))
    except ValueError:
        raise HTTPException(422, "That file could not be opened")
    same = hashlib.sha256(body.file.encode()).hexdigest()
    return _begin("eyes", lambda job: _read(job, pictures), same, body.group) | {"pages": len(pictures), "of": n}


@router.get("/jobs/{jid}", dependencies=[Depends(from_tusome)])
async def result(jid: str, wait: int = Query(default=0, ge=0, le=20)):
    job = _jobs.get(jid)
    if job is None:
        raise HTTPException(404, "That work is no longer here")
    for j in _jobs.values():
        if j is job or (job["group"] and j["group"] == job["group"]):
            j["asked"] = time.time()
    if wait and not job["ended"]:
        try:
            await asyncio.wait_for(job["event"].wait(), wait)
        except asyncio.TimeoutError:
            pass
    ahead = sum(1 for j in _jobs.values() if not j["ended"] and j["quality"] == job["quality"] and j["started"] < job["started"])
    return {"state": job["state"], "ahead": ahead, "text": job["text"],
            "error": job["error"] if job["state"] == "failed" else None, "model": job["model"]}


class ExampleIn(BaseModel):
    school: str = Field(max_length=40)
    source_id: int = Field(ge=1, le=2_000_000_000)
    title: str = Field(default="", max_length=300)
    question: str = Field(min_length=5, max_length=500)
    answer: str = Field(min_length=1, max_length=3000)


@router.post("/examples", dependencies=[Depends(from_tusome)])
def example(body: ExampleIn, db: Session = Depends(get_db)):
    """A question a teacher approved, with its answer: kept for fine-tuning (ai/finetune.py). Only the
    school this AI is trained for, and only what is already published to its learners: whatever is in
    a model's weights can come out for anyone."""
    if body.school != get_settings().tusome_school:
        return {"kept": False}
    row = db.scalar(select(FinetuneExample).where(FinetuneExample.source == "tusome", FinetuneExample.source_id == body.source_id))
    if row is None:
        row = FinetuneExample(source="tusome", source_id=body.source_id)
        db.add(row)
    row.question, row.answer, row.source_title = body.question, body.answer, body.title
    db.commit()
    return {"kept": True}
