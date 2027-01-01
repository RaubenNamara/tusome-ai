"""Fine-tuning: training a model's own weights on the school, so the knowledge goes into the model.

Train on the dashboard (app/ai/knowledge.py) teaches Tusome AI where to look things up; this goes
further and makes a new model file that has learned the school's answers itself:

1. Prepare examples: questions with their answers, from the taught answers (word for word), the
   staff page (built in code, exact) and the library (the default model writes questions a learner
   or parent would ask about each piece, with answers taken only from that piece). An admin checks
   them and switches off any that are wrong.
2. Train: scripts/finetune.py trains LoRA matrices on the original Qwen2.5 0.5B Instruct weights
   (models/hf), merges them in, and writes models/trained/tusome-trained-<run>.gguf. The original
   model files are never changed.
3. Use: the trained file replaces that model for everyone: "Tusome Swift" (or Classic) is now
   answered by it, through a small llama-server Tusome AI starts for it (BASES ports). There is no
   separate "trained" choice. "Use the original" on the dashboard goes back at any time.

Who may see what: only material for everyone goes into a model's weights, because anything in the
weights can come out for anyone who asks. Staff-only files and taught answers (marking guides,
answer keys) are never trained in; they reach teachers, HODs and admins only, by search at question
time, checked in code (knowledge.can_see) before the model is given anything.

Tusome Scholar (4B) cannot be trained on this computer (it needs about 20 GB of memory to train);
it gets the same knowledge by search, like every model.
"""

import asyncio
import atexit
import json
import logging
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import BACKEND_DIR, get_settings
from ..models import (AiModel, FinetuneExample, FinetuneRun, KnowledgeChunk, KnowledgeDoc, SchoolFact,
                      TaughtAnswer, User, utcnow)

from . import spelling

log = logging.getLogger(__name__)

ROOT = BACKEND_DIR.parent
BASES = {
    # model choice: original weights to train, what it is, port its trained server uses, batch, seconds per step here
    "swift": {"hf": "models/hf/qwen2.5-0.5b-instruct", "what": "Qwen2.5 0.5B Instruct", "port": 8094, "batch": 4, "step_s": 18},
    "classic": {"hf": "models/hf/qwen2.5-1.5b-instruct", "what": "Qwen2.5 1.5B Instruct", "port": 8095, "batch": 2, "step_s": 30},
}
NOT_TRAINABLE = {"scholar": "Tusome Scholar (4B) needs about 20 GB of memory to train, more than this computer has. "
                            "It still uses everything in the library and taught answers, by search."}
JOBS = ROOT / "models" / "trained" / "jobs"
OLD_TRAINED_KEY = "trained"  # the separate "Tusome Swift Trained" choice of the first version: removed
MAX_EXAMPLES = 3000
PER_PIECE = 3

_lock = threading.Lock()
_proc: dict = {"train": None, "servers": {}}  # servers: model key -> (process, file)


# ---------------------------------------------------------------------------- examples
def _school() -> str:
    return get_settings().school_name or "the school"


def system_prompt() -> str:
    return (f"You are Tusome AI, the assistant of {_school()}. Answer questions about the school "
            "correctly and briefly, and help learners with their studies.")


QA_SCHEMA = {
    "type": "object",
    "properties": {"pairs": {"type": "array", "minItems": 1, "maxItems": PER_PIECE, "items": {
        "type": "object",
        "properties": {"question": {"type": "string", "maxLength": 300}, "answer": {"type": "string", "maxLength": 600}},
        "required": ["question", "answer"]}}},
    "required": ["pairs"],
}


def _ask_pairs(llm, title: str, text: str) -> list[tuple[str, str]]:
    from ..llm import ChatMessage

    prompt = (f"School document: {title}\n\n{text}\n\n"
              f"Write up to {PER_PIECE} questions that a student, parent or teacher of {_school()} could ask "
              "about this text, each with a short, complete answer. Use ONLY facts written in the text: copy "
              "names, dates, times, amounts and numbers exactly, and say who or what each one is for (for "
              "example day scholars or boarders, O-level or A-level), as the text does. Each answer must answer its "
              "own question. Ask each question in a different way. Never invent anything that is not in the text, "
              "and skip anything the text does not say.")
    out = asyncio.run(llm.complete_json([ChatMessage("user", prompt)], QA_SCHEMA, max_tokens=700, timeout=120))
    pairs = []
    for p in out.get("pairs", [])[:PER_PIECE]:
        q, a = " ".join(str(p.get("question", "")).split()), " ".join(str(p.get("answer", "")).split())
        if len(q) > 8 and len(a) > 2 and checks_out(q, a, text):
            pairs.append((q[:500], a[:3000]))
    return pairs


_STOP = set("what which when where whose about there their these those does have with from that this much many "
            "they your will would could should school students student cost costs".split())
_NUMBER = re.compile(r"\d[\d,.:]*\d|\d")


def checks_out(question: str, answer: str, source: str) -> bool:
    """Throws away written examples that are likely wrong: a number the document does not have, an
    answer that says the document does not tell, or an answer about something else."""
    plain = source.replace(",", "")
    for n in _NUMBER.findall(answer):
        if n.replace(",", "").rstrip(".:") not in plain:
            return False
    low = answer.lower()
    if re.search(r"not (specified|mentioned|stated|provided in|given in|included in)|does not (say|specify|mention)", low):
        return False
    words = {w for w in re.findall(r"[a-z]{4,}", question.lower()) if w not in _STOP}
    return not words or any(w[:5] in low for w in words)


def _staff_pairs(db: Session) -> list[tuple[str, str, str]]:
    """Exact questions and answers about staff, from the staff page (the same code chat answers with)."""
    from . import staff_answers
    from .school_info import STAFF_DATA

    raw = db.scalar(select(SchoolFact.text).where(SchoolFact.kind == STAFF_DATA))
    if not raw:
        return []
    data = json.loads(raw)
    subjects = sorted({t["subject"] for t in data.get("teachers", []) if t.get("subject")})
    questions = [f"Who teaches {s}?" for s in subjects] + [f"Who is the head of the {s} department?" for s in subjects]
    questions += [f"Who is the {r['role']}?" for r in data.get("admin", [])[:20]]
    out = []
    for q in questions:
        try:
            a = staff_answers.answer(db, q)
        except Exception:  # noqa: BLE001
            a = None
        if a:
            text = a if isinstance(a, str) else getattr(a, "text", None) or str(a)
            text = re.sub(r"\n+\s*[*_]?From the school.*$", "", text, flags=re.S).strip()
            out.append((q, text, "Staff page"))
    return out


def prepare(run_id: int, include_library: bool = True) -> None:
    """Fills finetune_examples again (keeps the ones an admin added by hand). Runs in the background."""
    from ..db import new_session
    from ..llm import get_llm

    with new_session() as db:
        run = db.get(FinetuneRun, run_id)
        try:
            db.query(FinetuneExample).filter(FinetuneExample.source.not_in(("admin", "tusome"))).delete()
            db.commit()
            made = 0
            # only what everyone may see goes into the weights (staff-only answers stay out)
            for t in db.scalars(select(TaughtAnswer).where(TaughtAnswer.enabled.is_(True),
                                                           TaughtAnswer.audience == "everyone")):
                db.add(FinetuneExample(question=t.question, answer=t.answer, source="taught", source_id=t.id,
                                       source_title="Taught answer"))
                made += 1
            for q, a, title in _staff_pairs(db):
                db.add(FinetuneExample(question=q, answer=a, source="staff", source_title=title))
                made += 1
            db.commit()
            pieces = []
            if include_library:
                pieces = db.execute(
                    select(KnowledgeChunk.id, KnowledgeChunk.heading, KnowledgeChunk.text, KnowledgeDoc.title)
                    .join(KnowledgeDoc, KnowledgeDoc.id == KnowledgeChunk.doc_id)
                    .where(KnowledgeDoc.enabled.is_(True), KnowledgeDoc.state == "ready",
                           KnowledgeDoc.audience == "everyone")
                    .order_by(KnowledgeChunk.doc_id, KnowledgeChunk.seq)).all()
            run.total_steps, run.step, run.examples = len(pieces), 0, made
            db.commit()
            llm = get_llm()
            from .knowledge import looks_private

            for i, (cid, heading, text, title) in enumerate(pieces):
                if made >= MAX_EXAMPLES or _stop_file(run_id).exists():
                    break
                if looks_private(title, text):  # a marking guide shared by mistake is never trained in
                    continue
                try:
                    for q, a in _ask_pairs(llm, f"{title}{f' ({heading})' if heading else ''}", text):
                        db.add(FinetuneExample(question=q, answer=a, source="library", source_id=cid, source_title=title))
                        made += 1
                except Exception as e:  # noqa: BLE001  one piece failing does not stop the rest
                    log.warning("examples for piece %s failed: %s", cid, e)
                run.step, run.examples = i + 1, made
                db.commit()
            run.state = "stopped" if _stop_file(run_id).exists() else "done"
        except Exception as e:  # noqa: BLE001
            db.rollback()
            run = db.get(FinetuneRun, run_id)
            run.state, run.error = "failed", f"{type(e).__name__}: {e}"[:800]
        run.finished_at = utcnow()
        db.commit()


# ---------------------------------------------------------------------------- training
def _job_dir(run_id: int) -> Path:
    return JOBS / f"run-{run_id}"


def _stop_file(run_id: int) -> Path:
    return _job_dir(run_id) / "stop"


def busy(db: Session) -> FinetuneRun | None:
    return db.scalar(select(FinetuneRun).where(FinetuneRun.state == "running"))


def start_training(db: Session, user: User | None, base: str = "swift", epochs: int = 3) -> FinetuneRun:
    if base in NOT_TRAINABLE or base not in BASES:
        raise RuntimeError(NOT_TRAINABLE.get(base, "That model cannot be trained"))
    hf = BASES[base]["hf"]
    if not _weights_ready(hf):
        raise RuntimeError("The original model weights for training are missing (models/hf). See models/README.md.")
    rows = db.scalars(select(FinetuneExample).where(FinetuneExample.enabled.is_(True))).all()
    if len(rows) < 5:
        raise RuntimeError("Prepare at least 5 examples first")
    run = FinetuneRun(kind="train", base=base, epochs=epochs, examples=len(rows), stage="starting",
                      started_by=user.id if user and user.id else None)
    db.add(run)
    db.commit()
    job = _job_dir(run.id)
    job.mkdir(parents=True, exist_ok=True)
    sysmsg = system_prompt()
    data = [{"system": sysmsg, "question": r.question, "answer": r.answer} for r in rows]
    # About half the questions again with a slip of the fingers ("phyiscs", "scheem"), same answer, so
    # the trained model also reads questions typed in a hurry.
    rng = random.Random(run.id)
    for r in rows:
        if rng.random() < 0.5:
            bad = spelling.typo(r.question, rng)
            if bad != r.question:
                data.append({"system": sysmsg, "question": bad, "answer": r.answer})
    rng.shuffle(data)
    (job / "data.jsonl").write_text("\n".join(json.dumps(d, ensure_ascii=False) for d in data), encoding="utf-8")
    out = f"models/trained/tusome-{base}-trained-{run.id}.gguf"
    (job / "job.json").write_text(json.dumps({
        "base_hf": hf, "out": out, "epochs": epochs, "batch": BASES[base]["batch"], "threads": 8, "rank": 16, "alpha": 32,
        "lr": 2e-4, "max_len": 384}), encoding="utf-8")
    run.out_file = out
    db.commit()
    with _lock:
        _proc["train"] = subprocess.Popen(
            [sys.executable, str(BACKEND_DIR / "scripts" / "finetune.py"), str(job)], cwd=str(ROOT),
            stdout=open(job / "log.txt", "wb"), stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))  # chat stays responsive
    threading.Thread(target=_watch, args=(run.id,), daemon=True).start()
    return run


def _watch(run_id: int) -> None:
    """Copies the trainer's progress into the database until it ends; then puts the new model to use."""
    from ..db import new_session

    progress = _job_dir(run_id) / "progress.json"
    while True:
        time.sleep(2)
        proc = _proc.get("train")
        p = {}
        try:
            p = json.loads(progress.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        ended = proc is None or proc.poll() is not None
        with new_session() as db:
            run = db.get(FinetuneRun, run_id)
            if run is None:
                return
            run.stage = p.get("stage", run.stage)
            for k in ("step", "total_steps", "loss", "first_loss", "seconds_left"):
                if p.get(k) is not None:
                    setattr(run, k, p[k])
            if ended:
                if p.get("stage") == "done" and (ROOT / (run.out_file or "")).exists():
                    run.state, run.seconds_left = "done", 0
                    db.commit()
                    use(db, run)
                else:
                    run.state = "stopped" if _stop_file(run_id).exists() else "failed"
                    run.error = p.get("error") or "The trainer stopped unexpectedly (see models/trained/jobs)."
                run.finished_at = utcnow()
            db.commit()
        if ended:
            return


def stop(db: Session) -> bool:
    run = busy(db)
    if not run:
        return False
    _stop_file(run.id).parent.mkdir(parents=True, exist_ok=True)
    _stop_file(run.id).write_text("stop")
    return True


def _weights_ready(hf: str) -> bool:
    d = ROOT / hf
    return (d / "config.json").exists() and any(d.glob("*.safetensors")) and not any(d.glob("*.incomplete"))


def recover(db: Session) -> None:
    """At start-up: runs the API was watching when it stopped are marked as stopped; each model's trained
    version in use is served again."""
    for run in db.scalars(select(FinetuneRun).where(FinetuneRun.state == "running")):
        run.state, run.error, run.finished_at = "stopped", "Tusome AI was restarted during this run.", utcnow()
    old = db.get(AiModel, OLD_TRAINED_KEY)
    if old is not None:
        db.delete(old)
    db.commit()
    for run in db.scalars(select(FinetuneRun).where(FinetuneRun.active.is_(True))):
        if run.base in BASES and run.out_file and (ROOT / run.out_file).exists():
            _point(db, run.base, trained=True)
            serve(run.base, run.out_file)
        else:
            run.active = False
            _point(db, run.base, trained=False)
    db.commit()


# ---------------------------------------------------------------------------- serving trained versions
def _point(db: Session, key: str, trained: bool) -> None:
    """Points the model choice (Swift, Classic) at its trained version or back at the original."""
    m = db.get(AiModel, key)
    if m is None or key not in BASES:
        return
    if trained:
        m.model, m.base_url = f"tusome-{key}-trained", f"http://127.0.0.1:{BASES[key]['port']}"
    else:
        m.model, m.base_url = f"tusome-{key}", None


def llama_server():
    """The llama-server program: runtime/llama.cpp/llama-server.exe on Windows, llama-server elsewhere
    (on the server it is a link to the build made there)."""
    import os

    return ROOT / "runtime" / "llama.cpp" / ("llama-server.exe" if os.name == "nt" else "llama-server")


def serve(key: str, out_file: str) -> None:
    """Starts (or restarts) the model server for a model choice's trained version."""
    with _lock:
        old, old_file = _proc["servers"].get(key, (None, None))
        if old is not None and old.poll() is None:
            if old_file == out_file:
                return
            _end(old)
        exe = llama_server()
        if not exe.exists():
            log.warning("llama-server not found, the trained model is not served")
            return
        proc = subprocess.Popen(
            [str(exe), "-m", str(ROOT / out_file), "--alias", f"tusome-{key}-trained", "--host", "127.0.0.1",
             "--port", str(BASES[key]["port"]), "-c", "8192", "-t", "8", "--jinja"],
            cwd=str(ROOT), stdout=open(ROOT / f"trained-{key}.log", "wb"), stderr=subprocess.STDOUT)
        _proc["servers"][key] = (proc, out_file)


def unserve(key: str) -> None:
    with _lock:
        proc, _ = _proc["servers"].pop(key, (None, None))
        if proc is not None:
            _end(proc)


def _end(proc) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()


@atexit.register
def _shutdown() -> None:
    for proc, _ in list(_proc["servers"].values()):
        if proc.poll() is None:
            proc.terminate()
    t = _proc.get("train")
    if t is not None and t.poll() is None:
        t.terminate()


def use(db: Session, run: FinetuneRun) -> None:
    """From now on this model choice (Swift or Classic) answers with this run's trained version."""
    for other in db.scalars(select(FinetuneRun).where(FinetuneRun.active.is_(True), FinetuneRun.base == run.base)):
        other.active = False
    run.active = True
    _point(db, run.base, trained=True)
    db.commit()
    serve(run.base, run.out_file)


def use_original(db: Session, key: str) -> None:
    for run in db.scalars(select(FinetuneRun).where(FinetuneRun.active.is_(True), FinetuneRun.base == key)):
        run.active = False
    _point(db, key, trained=False)
    db.commit()
    unserve(key)


def status(db: Session) -> dict:
    runs = db.scalars(select(FinetuneRun).order_by(FinetuneRun.id.desc()).limit(12)).all()
    by_source: dict[str, int] = {}
    for src, on in db.execute(select(FinetuneExample.source, FinetuneExample.enabled)):
        if on:
            by_source[src] = by_source.get(src, 0) + 1
    names = {m.key: m.name for m in db.scalars(select(AiModel))}
    models = []
    for key in ("swift", "classic", "scholar"):
        active = next((r for r in runs if r.active and r.base == key), None)
        proc, _ = _proc["servers"].get(key, (None, None))
        b = BASES.get(key)
        models.append({
            "key": key, "name": names.get(key, key.title()), "trainable": b is not None,
            "why_not": NOT_TRAINABLE.get(key), "what": b["what"] if b else "Qwen3 4B Instruct",
            "ready": bool(b and _weights_ready(b["hf"])), "step_s": b["step_s"] if b else None,
            "batch": b["batch"] if b else None, "trained_run": active.id if active else None,
            "serving": bool(proc is not None and proc.poll() is None)})
    return {
        "examples": sum(by_source.values()), "by_source": by_source, "models": models,
        "runs": [{
            "id": r.id, "kind": r.kind, "base": r.base, "state": r.state, "stage": r.stage, "examples": r.examples,
            "epochs": r.epochs, "step": r.step, "total_steps": r.total_steps, "loss": r.loss, "first_loss": r.first_loss,
            "seconds_left": r.seconds_left, "active": r.active, "error": r.error, "out_file": r.out_file,
            "started_at": r.started_at, "finished_at": r.finished_at} for r in runs],
    }
