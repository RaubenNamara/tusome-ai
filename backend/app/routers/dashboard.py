"""The admin dashboard: what is happening, the models people can choose, and the Tusome AI library
(files and taught answers the assistants answer from). Plus the model list everyone's message box
shows."""

from __future__ import annotations

import re
import uuid
from datetime import timedelta

from fastapi import (APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile,
                     status)
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..ai import finetune, knowledge, model_choice, pronounce
from ..ai.school_info import STAFF_DATA
from ..db import get_db, new_session
from ..models import (AiModel, Conversation, KnowledgeChunk, KnowledgeDoc, Message, Role, SchoolFact,
                      FinetuneExample, FinetuneRun, Pronunciation, TaughtAnswer, TrainingRun, User, utcnow)
from ..security import audit, current_user, require_roles

router = APIRouter(tags=["dashboard"])
def admin_only(user: User = Depends(current_user)) -> User:
    """The Tusome team only (see User.can_dashboard): not a school's own admins."""
    if not user.can_dashboard:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The AI Dashboard is open from Tusome's developer portal only")
    return user
AUDIENCES = ("everyone", "staff")


# --------------------------------------------------------------------------- models
@router.get("/api/models")
def models_to_choose(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The models under the message box: switched-on ones this person may use, with whether each
    is running."""
    return [model_choice.describe(m) for m in model_choice.all_models(db) if model_choice.allowed(m, user)]


class ModelPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=60)
    description: str | None = Field(None, max_length=200)
    enabled: bool | None = None
    default: bool | None = None
    model: str | None = Field(None, min_length=1, max_length=120)
    base_url: str | None = Field(None, max_length=300)


def _model_out(m: AiModel) -> dict:
    return {**model_choice.describe(m), "enabled": m.enabled, "model": m.model, "base_url": m.base_url or ""}


@router.get("/api/admin/models")
def admin_models(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    return [_model_out(m) for m in model_choice.all_models(db)]


@router.patch("/api/admin/models/{key}")
def update_model(key: str, body: ModelPatch, request: Request, admin: User = Depends(admin_only),
                 db: Session = Depends(get_db)):
    m = db.get(AiModel, key)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Model not found")
    changes = body.model_dump(exclude_none=True)
    if body.base_url is not None and body.base_url.strip() and not re.match(r"^https?://", body.base_url.strip()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The server address must start with http:// or https://")
    if body.enabled is False and m.is_default:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Make another model the default before switching this one off")
    for field in ("name", "description", "model"):
        if getattr(body, field) is not None:
            setattr(m, field, getattr(body, field).strip())
    if body.base_url is not None:
        m.base_url = body.base_url.strip() or None
    if body.enabled is not None:
        m.enabled = body.enabled
    if body.default:
        model_choice.make_default(db, key)
    audit(db, "model_updated", admin, request, target=key, **changes)
    db.commit()
    db.refresh(m)
    return _model_out(m)


# --------------------------------------------------------------------------- overview
@router.get("/api/admin/overview")
def overview(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    now = utcnow()
    week = now - timedelta(days=7)
    day = now - timedelta(days=1)
    roles = dict(db.execute(select(User.role, func.count(User.id)).where(User.is_active.is_(True))
                            .group_by(User.role)).all())
    asked_week = db.scalar(select(func.count(Message.id)).where(Message.sender == "user", Message.created_at >= week))
    asked_day = db.scalar(select(func.count(Message.id)).where(Message.sender == "user", Message.created_at >= day))
    people_week = db.scalar(select(func.count(func.distinct(Conversation.user_id)))
                            .join(Message, Message.conversation_id == Conversation.id)
                            .where(Message.sender == "user", Message.created_at >= week))
    by_model = dict(db.execute(select(Message.model, func.count(Message.id))
                               .where(Message.sender == "assistant", Message.created_at >= week)
                               .group_by(Message.model)).all())
    names = {m.model: m.name for m in model_choice.all_models(db)}
    default = model_choice.default_model(db)
    names["local"] = default.name if default else "local"  # answers from before models could be chosen
    totals: dict[str, int] = {}
    for k, v in by_model.items():
        name = names.get(k, k or "Written in code")
        totals[name] = totals.get(name, 0) + v
    used = sorted(({"name": k, "answers": v} for k, v in totals.items()), key=lambda x: -x["answers"])
    docs = db.execute(select(KnowledgeDoc.state, func.count(KnowledgeDoc.id)).group_by(KnowledgeDoc.state)).all()
    facts = db.execute(select(func.count(SchoolFact.id), func.max(SchoolFact.updated_at))
                       .where(SchoolFact.kind != STAFF_DATA)).one()
    return {
        "people": roles,
        "questions_today": asked_day,
        "questions_week": asked_week,
        "people_week": people_week,
        "answers_by_model": used,
        "library": {
            "files": sum(n for _, n in docs),
            "states": dict(docs),
            "pieces": db.scalar(select(func.count(KnowledgeChunk.id))),
            "answers": db.scalar(select(func.count(TaughtAnswer.id))),
        },
        "school_facts": {"cards": facts[0], "updated": facts[1]},
        "training": knowledge.training_status(db),
        "models": [_model_out(m) for m in model_choice.all_models(db)],
    }


# --------------------------------------------------------------------------- library files
class DocPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    audience: str | None = Field(None, pattern=knowledge.AUDIENCE_PATTERN)
    enabled: bool | None = None
    note: str | None = Field(None, max_length=300)


def _doc_out(d: KnowledgeDoc) -> dict:
    return {
        "id": d.id, "title": d.title, "filename": d.filename, "type": knowledge.TYPES.get(_ext(d.filename), "File"),
        "size": d.size, "audience": d.audience, "enabled": d.enabled, "state": d.state, "error": d.error,
        "chars": d.chars, "pieces": d.pieces, "note": d.note, "created_at": d.created_at, "updated_at": d.updated_at,
    }


def _ext(name: str) -> str:
    m = re.search(r"\.[A-Za-z0-9]{1,5}$", name)
    return m.group(0).lower() if m else ""


def _own_doc(db: Session, doc_id: int) -> KnowledgeDoc:
    d = db.get(KnowledgeDoc, doc_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    return d


def read_in_background(doc_id: int) -> None:
    """Runs after the upload answers (a scanned PDF is read page by page, which takes a while)."""
    with new_session() as s:
        d = s.get(KnowledgeDoc, doc_id)
        if d is not None:
            knowledge.process(s, d)
    knowledge.clear_cache()


@router.get("/api/admin/library")
def library(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    return [_doc_out(d) for d in db.scalars(select(KnowledgeDoc).order_by(KnowledgeDoc.id.desc()))]


@router.post("/api/admin/library", status_code=201)
async def add_file(
    request: Request,
    tasks: BackgroundTasks,
    file: UploadFile = File(...),
    title: str = Form("", max_length=200),
    audience: str = Form("everyone", pattern=knowledge.AUDIENCE_PATTERN),
    note: str = Form("", max_length=300),
    admin: User = Depends(admin_only),
    db: Session = Depends(get_db),
):
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", (file.filename or "file")).strip()[:200] or "file"
    ext = _ext(name)
    if ext not in knowledge.TYPES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Add a PDF, Word, Excel, PowerPoint, CSV or text file")
    data = await file.read(knowledge.MAX_BYTES + 1)
    if len(data) > knowledge.MAX_BYTES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The file is larger than 40 MB")
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The file is empty")
    knowledge.STORAGE.mkdir(parents=True, exist_ok=True)
    stored = f"{uuid.uuid4().hex}{ext}"
    (knowledge.STORAGE / stored).write_bytes(data)
    clean_title = title.strip() or re.sub(r"[_-]+", " ", name.rsplit(".", 1)[0]).strip() or name
    d = KnowledgeDoc(title=clean_title[:200], filename=name, stored=stored, size=len(data), audience=audience,
                     note=note.strip(), added_by=admin.id, state="reading")
    db.add(d)
    db.flush()
    audit(db, "library_file_added", admin, request, target_id=d.id, filename=name, audience=audience)
    db.commit()
    tasks.add_task(read_in_background, d.id)
    return _doc_out(d)


@router.patch("/api/admin/library/{doc_id}")
def update_file(doc_id: int, body: DocPatch, request: Request, admin: User = Depends(admin_only),
                db: Session = Depends(get_db)):
    d = _own_doc(db, doc_id)
    changes = body.model_dump(exclude_none=True)
    if body.title is not None:
        d.title = body.title.strip()
    if body.note is not None:
        d.note = body.note.strip()
    if body.audience is not None:
        d.audience = body.audience
    if body.enabled is not None:
        d.enabled = body.enabled
    # Answers that came from this file follow it.
    for a in db.scalars(select(TaughtAnswer).where(TaughtAnswer.doc_id == d.id)):
        a.audience, a.enabled, a.updated_at = d.audience, d.enabled, utcnow()
    d.updated_at = utcnow()
    audit(db, "library_file_updated", admin, request, target_id=d.id, **changes)
    db.commit()
    knowledge.clear_cache()
    return _doc_out(d)


@router.post("/api/admin/library/{doc_id}/reread")
def reread_file(doc_id: int, tasks: BackgroundTasks, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    d = _own_doc(db, doc_id)
    d.state, d.error, d.updated_at = "reading", None, utcnow()
    db.commit()
    tasks.add_task(read_in_background, d.id)
    return _doc_out(d)


@router.delete("/api/admin/library/{doc_id}", status_code=204)
def delete_file(doc_id: int, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    d = _own_doc(db, doc_id)
    path = knowledge.STORAGE / d.stored
    db.query(KnowledgeChunk).filter(KnowledgeChunk.doc_id == d.id).delete()
    db.query(TaughtAnswer).filter(TaughtAnswer.doc_id == d.id).delete()
    audit(db, "library_file_deleted", admin, request, target_id=d.id, filename=d.filename)
    db.delete(d)
    db.commit()
    path.unlink(missing_ok=True)
    knowledge.clear_cache()


@router.get("/api/admin/library/{doc_id}/pieces")
def file_pieces(doc_id: int, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    """What the assistants read from this file: its text, piece by piece, and its answers."""
    d = _own_doc(db, doc_id)
    chunks = db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.doc_id == d.id).order_by(KnowledgeChunk.seq))
    answers = db.scalars(select(TaughtAnswer).where(TaughtAnswer.doc_id == d.id).order_by(TaughtAnswer.id))
    return {
        "file": _doc_out(d),
        "pieces": [{"heading": c.heading, "text": c.text} for c in chunks],
        "answers": [{"question": a.question, "answer": a.answer} for a in answers],
    }


@router.get("/api/admin/library/{doc_id}/file")
def download_file(doc_id: int, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    d = _own_doc(db, doc_id)
    path = knowledge.STORAGE / d.stored
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The file is no longer stored")
    return FileResponse(path, filename=d.filename)


# --------------------------------------------------------------------------- taught answers
class AnswerIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    answer: str = Field(min_length=1, max_length=6000)
    audience: str = Field("everyone", pattern=knowledge.AUDIENCE_PATTERN)
    enabled: bool = True


class AnswerPatch(BaseModel):
    question: str | None = Field(None, min_length=3, max_length=500)
    answer: str | None = Field(None, min_length=1, max_length=6000)
    audience: str | None = Field(None, pattern=knowledge.AUDIENCE_PATTERN)
    enabled: bool | None = None


def _answer_out(a: TaughtAnswer, files: dict[int, str] | None = None) -> dict:
    return {"id": a.id, "question": a.question, "answer": a.answer, "audience": a.audience, "enabled": a.enabled,
            "from_file": (files or {}).get(a.doc_id) if a.doc_id else None, "updated_at": a.updated_at}


@router.get("/api/admin/answers")
def answers(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    files = dict(db.execute(select(KnowledgeDoc.id, KnowledgeDoc.title)).all())
    return [_answer_out(a, files) for a in db.scalars(select(TaughtAnswer).order_by(TaughtAnswer.id.desc()))]


@router.post("/api/admin/answers", status_code=201)
def add_answer(body: AnswerIn, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    a = TaughtAnswer(question=body.question.strip(), answer=body.answer.strip(), audience=body.audience,
                     enabled=body.enabled, added_by=admin.id)
    db.add(a)
    db.flush()
    audit(db, "answer_taught", admin, request, target_id=a.id)
    db.commit()
    knowledge.clear_cache()
    return _answer_out(a)


@router.patch("/api/admin/answers/{answer_id}")
def update_answer(answer_id: int, body: AnswerPatch, request: Request, admin: User = Depends(admin_only),
                  db: Session = Depends(get_db)):
    a = db.get(TaughtAnswer, answer_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found")
    for field in ("question", "answer"):
        if getattr(body, field) is not None:
            setattr(a, field, getattr(body, field).strip())
    if body.audience is not None:
        a.audience = body.audience
    if body.enabled is not None:
        a.enabled = body.enabled
    a.updated_at = utcnow()
    audit(db, "answer_updated", admin, request, target_id=a.id)
    db.commit()
    knowledge.clear_cache()
    return _answer_out(a)


@router.delete("/api/admin/answers/{answer_id}", status_code=204)
def delete_answer(answer_id: int, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    a = db.get(TaughtAnswer, answer_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found")
    audit(db, "answer_deleted", admin, request, target_id=a.id)
    db.delete(a)
    db.commit()
    knowledge.clear_cache()


# --------------------------------------------------------------------------- try a question
class TryIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    role: str = Field("student", pattern="^(student|teacher|hod|admin)$")


@router.post("/api/admin/library/try")
def try_question(body: TryIn, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    """What the library gives a question, as someone with `role` would ask it: the taught answer
    given word for word, or the material sent with the question."""
    who = User(id=0, username="try", full_name="try", role=body.role, password_hash="")
    taught = knowledge.taught_answer(db, who, body.question)
    found = knowledge.search(db, who, body.question)
    related = knowledge.related_answers(db, who, body.question)
    return {
        "taught": {"question": taught[0], "answer": taught[1]} if taught else None,
        "related": [{"question": q, "answer": a} for q, a in related],
        "pieces": [{"title": f.title, "heading": f.heading, "text": f.text, "how": f.how, "score": f.score}
                   for f in found],
    }


# --------------------------------------------------------------------------- training
class TrainIn(BaseModel):
    full: bool = False  # every piece again, not only the ones added since the last run


@router.get("/api/admin/training")
def training(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    return {**knowledge.training_status(db), "model": "BGE-small-en v1.5 (384-number meaning vectors)",
            "method": "Retrieval-augmented generation: meaning vectors (cosine similarity) plus word ranking (TF-IDF)"}


@router.post("/api/admin/training", status_code=202)
def train_now(body: TrainIn, request: Request, tasks: BackgroundTasks, admin: User = Depends(admin_only),
              db: Session = Depends(get_db)):
    """Train: the search model reads the library pieces in the background (progress on GET)."""
    run = knowledge.start_training(db, admin, full=body.full)
    if run is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Training is already running")
    audit(db, "training_started", admin, request, target_id=run.id, full=body.full)
    db.commit()
    tasks.add_task(knowledge.train, run.id)
    return knowledge.training_status(db)



@router.delete("/api/admin/training/runs/{run_id}")
def forget_run(run_id: int, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Clear one run from the history. What was learned stays: this is only the record of the run."""
    run = db.get(TrainingRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if run.state == "running":
        raise HTTPException(status.HTTP_409_CONFLICT, "This run is still training")
    db.delete(run)
    audit(db, "training_run_cleared", admin, request, target_id=run_id)
    db.commit()
    return knowledge.training_status(db)


@router.delete("/api/admin/training/runs")
def forget_runs(request: Request, which: str = "all", admin: User = Depends(admin_only),
                db: Session = Depends(get_db)):
    """Clear the history: which=failed only the stopped runs, which=all every finished run."""
    if which not in ("all", "failed"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "which must be all or failed")
    q = select(TrainingRun).where(TrainingRun.state != "running")
    if which == "failed":
        q = q.where(TrainingRun.state.not_in(("done",)))
    runs = db.scalars(q).all()
    for r in runs:
        db.delete(r)
    audit(db, "training_runs_cleared", admin, request, which=which, count=len(runs))
    db.commit()
    return knowledge.training_status(db)

# ---------------------------------------------------------------- pronunciation (how the voice says words)
class SayIn(BaseModel):
    written: str = Field(min_length=1, max_length=80)
    spoken: str = Field(min_length=1, max_length=200)
    match_case: bool = False
    enabled: bool = True


class SayPatch(BaseModel):
    written: str | None = Field(None, min_length=1, max_length=80)
    spoken: str | None = Field(None, min_length=1, max_length=200)
    match_case: bool | None = None
    enabled: bool | None = None


class ListenIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    voice: str = "female_uk"


def _say_out(p: Pronunciation) -> dict:
    return {"id": p.id, "written": p.written, "spoken": p.spoken, "match_case": p.match_case, "enabled": p.enabled}


@router.get("/api/admin/pronunciations")
def pronunciations(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    rows = db.scalars(select(Pronunciation).order_by(func.lower(Pronunciation.written))).all()
    return [_say_out(p) for p in rows]


def _clash(db: Session, written: str, match_case: bool, not_id: int | None = None) -> None:
    """One rule per word: "namagoma" clashes with "Namagoma" unless both keep to their capitals."""
    for other in db.scalars(select(Pronunciation).where(func.lower(Pronunciation.written) == written.lower())):
        if other.id != not_id and (other.written == written or not (match_case and other.match_case)):
            raise HTTPException(status.HTTP_409_CONFLICT, f'"{other.written}" is already in the list: change it there')


def _clean_written(w: str) -> str:
    w = " ".join(w.split())
    if not any(ch.isalnum() for ch in w):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Type the word as it is written")
    return w


@router.post("/api/admin/pronunciations", status_code=201)
def add_pronunciation(body: SayIn, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    written = _clean_written(body.written)
    _clash(db, written, body.match_case)
    p = Pronunciation(written=written, spoken=" ".join(body.spoken.split()), match_case=body.match_case,
                      enabled=body.enabled, added_by=admin.id)
    db.add(p)
    db.flush()
    audit(db, "pronunciation_added", admin, request, target_id=p.id, written=written, spoken=p.spoken)
    db.commit()
    pronounce.forget()
    return _say_out(p)


@router.patch("/api/admin/pronunciations/{say_id}")
def update_pronunciation(say_id: int, body: SayPatch, request: Request, admin: User = Depends(admin_only),
                         db: Session = Depends(get_db)):
    p = db.get(Pronunciation, say_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    changes = body.model_dump(exclude_none=True)
    if "written" in changes:
        changes["written"] = _clean_written(changes["written"])
    if "written" in changes or "match_case" in changes:
        _clash(db, changes.get("written", p.written), changes.get("match_case", p.match_case), p.id)
    if "spoken" in changes:
        changes["spoken"] = " ".join(changes["spoken"].split())
    for k, v in changes.items():
        setattr(p, k, v)
    p.updated_at = utcnow()
    audit(db, "pronunciation_updated", admin, request, target_id=p.id, **changes)
    db.commit()
    pronounce.forget()
    return _say_out(p)


@router.delete("/api/admin/pronunciations/{say_id}", status_code=204)
def delete_pronunciation(say_id: int, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    p = db.get(Pronunciation, say_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    audit(db, "pronunciation_deleted", admin, request, target_id=p.id, written=p.written)
    db.delete(p)
    db.commit()
    pronounce.forget()


@router.post("/api/admin/pronunciations/listen")
def listen(body: ListenIn, _: User = Depends(admin_only)):
    """Says a test sentence with the current list, and shows the words the voice was given."""
    from .. import speech

    try:
        out = speech.synthesize(body.text, body.voice if body.voice in speech.VOICES else speech.DEFAULT_VOICE)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    except Exception:  # the voice engine is not installed or failed to load
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The voice is not available on this server")
    return {**out, "said": " ".join(speech.speakable(pronounce.voice_text(s)) for s in speech.split_sentences(body.text))}


@router.get("/api/admin/pronunciations/names")
def local_name_sounds(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    """The staff names read the local way, with how each will sound, so a wrong one can be fixed."""
    from ..ai import local_names
    from ..config import get_settings

    names = local_names.staff_names()
    fixed = {w.lower() for w in db.scalars(select(Pronunciation.written).where(Pronunciation.enabled.is_(True)))}
    out = [{"name": w.title(), "said": local_names.respell(w.title()), "fixed": w in fixed}
           for w in sorted(names) if local_names.is_local(w.title(), names)]
    return {"on": get_settings().local_names, "names": out}


# ---------------------------------------------------------------- fine-tuning (training the model's own weights)
class PrepareIn(BaseModel):
    library: bool = True


class FinetuneIn(BaseModel):
    epochs: int = Field(3, ge=1, le=10)
    base: str = Field("swift", pattern="^(swift|classic|scholar)$")


class ExampleIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    answer: str = Field(min_length=1, max_length=3000)


class ExamplePatch(BaseModel):
    question: str | None = Field(None, min_length=3, max_length=500)
    answer: str | None = Field(None, min_length=1, max_length=3000)
    enabled: bool | None = None


def _example_out(e: FinetuneExample) -> dict:
    return {"id": e.id, "question": e.question, "answer": e.answer, "source": e.source,
            "source_title": e.source_title, "enabled": e.enabled}


@router.get("/api/admin/finetune")
def finetune_status(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    return finetune.status(db)


@router.get("/api/admin/finetune/examples")
def finetune_examples(q: str = "", source: str = "", offset: int = 0, _: User = Depends(admin_only),
                      db: Session = Depends(get_db)):
    query = select(FinetuneExample)
    if source:
        query = query.where(FinetuneExample.source == source)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.where(func.lower(FinetuneExample.question + " " + FinetuneExample.answer).like(like))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(FinetuneExample.id.desc()).offset(max(0, offset)).limit(50)).all()
    return {"total": total, "examples": [_example_out(e) for e in rows]}


@router.post("/api/admin/finetune/examples", status_code=201)
def add_example(body: ExampleIn, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    e = FinetuneExample(question=" ".join(body.question.split()), answer=body.answer.strip(), source="admin",
                        source_title="Added by hand")
    db.add(e)
    db.flush()
    audit(db, "finetune_example_added", admin, request, target_id=e.id)
    db.commit()
    return _example_out(e)


@router.patch("/api/admin/finetune/examples/{ex_id}")
def update_example(ex_id: int, body: ExamplePatch, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    e = db.get(FinetuneExample, ex_id)
    if e is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(e, k, v)
    db.commit()
    return _example_out(e)


@router.delete("/api/admin/finetune/examples/{ex_id}", status_code=204)
def delete_example(ex_id: int, _: User = Depends(admin_only), db: Session = Depends(get_db)):
    e = db.get(FinetuneExample, ex_id)
    if e is not None:
        db.delete(e)
        db.commit()


@router.post("/api/admin/finetune/prepare", status_code=202)
def prepare_examples(body: PrepareIn, request: Request, tasks: BackgroundTasks, admin: User = Depends(admin_only),
                     db: Session = Depends(get_db)):
    if finetune.busy(db):
        raise HTTPException(status.HTTP_409_CONFLICT, "Something is already running: wait for it or stop it")
    run = FinetuneRun(kind="prepare", stage="writing", started_by=admin.id)
    db.add(run)
    db.flush()
    audit(db, "finetune_prepare", admin, request, target_id=run.id, library=body.library)
    db.commit()
    tasks.add_task(finetune.prepare, run.id, body.library)
    return finetune.status(db)


@router.post("/api/admin/finetune/train", status_code=202)
def finetune_train(body: FinetuneIn, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    if finetune.busy(db):
        raise HTTPException(status.HTTP_409_CONFLICT, "Something is already running: wait for it or stop it")
    try:
        run = finetune.start_training(db, admin, body.base, body.epochs)
    except RuntimeError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    audit(db, "finetune_started", admin, request, target_id=run.id, base=body.base, epochs=body.epochs,
          examples=run.examples)
    db.commit()
    return finetune.status(db)


@router.post("/api/admin/finetune/stop")
def finetune_stop(request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    if not finetune.stop(db):
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing is running")
    audit(db, "finetune_stopped", admin, request)
    db.commit()
    return finetune.status(db)


@router.post("/api/admin/finetune/runs/{run_id}/use")
def finetune_use(run_id: int, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    run = db.get(FinetuneRun, run_id)
    if run is None or run.kind != "train" or run.state != "done" or not run.out_file:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No finished model from that run")
    finetune.use(db, run)
    audit(db, "finetune_model_used", admin, request, target_id=run.id)
    db.commit()
    return finetune.status(db)


@router.post("/api/admin/finetune/models/{key}/original")
def finetune_original(key: str, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Goes back to the original (untrained) version of Swift or Classic."""
    if key not in finetune.BASES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    finetune.use_original(db, key)
    audit(db, "finetune_original", admin, request, target=key)
    db.commit()
    return finetune.status(db)
