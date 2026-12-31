"""Making files: documents (Word, PDF), spreadsheets (Excel), slides
(PowerPoint), charts and pictures; plus "My files".

The model only ever writes Markdown (or chart data as JSON); code builds
the actual file. That is how the file always opens correctly, and how
labels in charts stay exact."""

import json
import re
import uuid
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..ai import fair, ncdc, spelling
from ..config import BACKEND_DIR, get_settings
from ..db import get_db, new_session
from ..llm import ChatMessage, LLMUnavailable, get_llm
from ..models import Conversation, GeneratedFile, Message, Role, User, utcnow
from ..prompts import system_prompt
from ..render import WRITERS, parse, title_of
from ..render import chart as charts
from ..security import current_user
from .chat import _sse

router = APIRouter(tags=["files"])
FILES_DIR = BACKEND_DIR / "storage" / "files"
STAFF = {Role.teacher.value, Role.hod.value, Role.admin.value}
# NCDC lesson plans and schemes of work, with what to show while the model fills them in.
NCDC_TEMPLATES = {"lesson_plan": "Filling in the NCDC lesson plan...", "scheme_of_work": "Planning the weeks (NCDC)..."}

DOC_FORMATS = {"docx", "pdf", "xlsx", "pptx"}
MIME = {k: v[1] for k, v in WRITERS.items()} | {"png": "image/png"}
EXT_LABEL = {"docx": "Word", "pdf": "PDF", "xlsx": "Excel", "pptx": "PowerPoint", "png": "Image"}

# Each template: who may use it, its default format, and what to tell the model.
TEMPLATES: dict[str, dict] = {
    "free": {
        "label": "Anything (describe it)", "staff": False, "format": "docx",
        "guide": "Write the document the user asks for. Organise it with clear headings.",
    },
    "notes": {
        "label": "Study notes", "staff": False, "format": "pdf",
        "guide": "Write clear study notes for a Ugandan secondary school learner: a short introduction, headings "
                 "for each sub-topic, key terms in bold with definitions, a worked example where useful, and a "
                 "short summary list at the end.",
    },
    "revision": {
        "label": "Revision questions", "staff": False, "format": "pdf",
        "guide": "Write revision questions: Section A, 5 short-answer questions; Section B, 2 longer structured "
                 "questions. Then a heading 'Answers' with brief answers.",
    },
    # NCDC layouts, filled in by app/ai/ncdc.py (the guide is not used).
    "lesson_plan": {"label": "Lesson plan (NCDC)", "staff": True, "format": "docx", "guide": ""},
    "scheme_of_work": {"label": "Scheme of work (NCDC)", "staff": True, "format": "docx", "guide": ""},
    "question_paper": {
        "label": "Question paper", "staff": True, "format": "docx",
        "guide": "Write a test paper: a heading with subject, class, time allowed and total marks; Instructions to "
                 "candidates; Section A, multiple-choice questions with options A to D; Section B, structured "
                 "questions with marks shown in brackets. Do NOT write any answers inside Section A or Section B: "
                 "candidates receive those pages. Only after all questions, add a heading 'Marking guide' with the "
                 "answers and how marks are awarded.",
    },
    "mark_sheet": {
        "label": "Mark sheet", "staff": True, "format": "xlsx",
        "guide": "Write a blank mark sheet as ONE table with columns No. | Learner name | the assessments the user "
                 "names (or Test 1 | Test 2 | Exam) | Total | Grade | Comment. Give 30 numbered rows with the "
                 "learner names written as Learner 1, Learner 2 and so on, and empty mark cells. Never invent "
                 "real names or marks.",
    },
    "slides": {
        "label": "Teaching slides", "staff": True, "format": "pptx",
        "guide": "Write content for teaching slides: one heading (##) per slide, 3 to 6 short bullet points under "
                 "each, 6 to 10 slides in all, ending with a summary slide and a slide of 3 questions.",
    },
}

FORMAT_HINT = {
    "docx": "",
    "pdf": "",
    "xlsx": "This will become an Excel spreadsheet: put the content in Markdown tables (one table per sheet, "
            "with a short heading above each).",
    "pptx": "This will become PowerPoint slides: one ## heading per slide with short bullet points.",
}


def _cell(v) -> str:
    return " ".join(str(v or "").replace("|", "/").split())


_TEXT = {"type": "string"}
# Table-shaped documents are filled in as fixed columns (the model's output
# is forced to match), then code builds the table. A small model asked for
# "one table" in Markdown often writes headings instead.
STRUCTURED: dict[str, dict] = {
    "mark_sheet": {
        "status": "Setting up the mark sheet...",
        "prompt": "Read the user's request and give a title (subject, class, term) and the list of assessments to "
                  "record, in order. If none are named use Test 1, Test 2, Exam.",
        "schema": {
            "type": "object",
            "properties": {"title": _TEXT, "assessments": {"type": "array", "items": _TEXT, "minItems": 1, "maxItems": 10}},
            "required": ["title", "assessments"],
        },
        # Rows are written by code: never invented names or marks.
        "to_md": lambda d: (
            f"# {_cell(d['title'])}\n\n"
            f"| No. | Learner name | {' | '.join(_cell(a) for a in d['assessments'])} | Total | Grade | Comment |\n"
            f"|{'---|' * (len(d['assessments']) + 5)}\n"
            + "\n".join(f"| {i} | Learner {i} |{' |' * (len(d['assessments']) + 3)}" for i in range(1, 31))
        ),
    },
}


class CreateIn(BaseModel):
    kind: str = Field(pattern="^(document|chart|image)$")
    format: str = Field(default="docx", pattern="^(docx|pdf|xlsx|pptx|png)$")
    template: str = "free"
    prompt: str = Field(min_length=3, max_length=6000)


class FileOut(BaseModel):
    id: int
    format: str
    kind: str
    template: str | None
    title: str
    size: int
    created_at: str
    download: str


class ExportIn(BaseModel):
    format: str = Field(pattern="^(docx|pdf|xlsx|pptx)$")


class ConvertIn(BaseModel):
    format: str = Field(pattern="^(docx|pdf|xlsx|pptx)$")


def _out(f: GeneratedFile) -> FileOut:
    return FileOut(id=f.id, format=f.format, kind=f.kind, template=f.template, title=f.title, size=f.size,
                   created_at=f.created_at.isoformat(), download=f"/api/files/{f.id}/download")


def _safe_name(title: str, ext: str) -> str:
    base = re.sub(r"[^A-Za-z0-9 ._-]+", "", title).strip()[:80] or "Tusome AI"
    return f"{base}.{ext}"


def _save(db: Session, user: User, data: bytes, *, fmt: str, kind: str, title: str, template: str | None,
          prompt: str | None, source: str | None) -> GeneratedFile:
    folder = FILES_DIR / str(user.id)
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"{uuid.uuid4().hex}.{fmt}"
    (folder / stored).write_bytes(data)
    f = GeneratedFile(user_id=user.id, format=fmt, kind=kind, template=template, title=title[:200], prompt=prompt,
                      source=source, stored_name=stored, size=len(data))
    db.add(f)
    db.commit()
    return f


def _own_file(db: Session, user: User, file_id: int) -> GeneratedFile:
    f = db.scalar(select(GeneratedFile).where(GeneratedFile.id == file_id, GeneratedFile.user_id == user.id))
    if f is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    return f


def build_document(md: str, fmt: str, fallback_title: str) -> tuple[bytes, str]:
    blocks = parse(md)
    if not blocks:
        raise ValueError("The answer was empty")
    title = title_of(blocks, fallback_title)
    return WRITERS[fmt][0](blocks, title), title


@router.get("/api/create/templates")
def templates(user: User = Depends(current_user)):
    return [
        {"id": k, "label": t["label"], "format": t["format"]}
        for k, t in TEMPLATES.items()
        if not t["staff"] or user.role in STAFF
    ]


@router.post("/api/create")
async def create(body: CreateIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    tpl = TEMPLATES.get(body.template)
    if tpl is None or (tpl["staff"] and user.role not in STAFF):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unknown template")
    read = spelling.fix(None, body.prompt)  # "scheem of work for ict si" read as meant
    plan = body.template if body.template in NCDC_TEMPLATES else ncdc.wants(read)
    if plan and user.role not in STAFF:
        # Lesson plans and schemes of work are for staff, whichever template is chosen.
        raise HTTPException(status.HTTP_403_FORBIDDEN, ncdc.refusal(user, plan))
    # "Anything (describe it)" asking for a lesson plan or scheme of work gets the NCDC layout too.
    ncdc_kind = plan if body.kind == "document" and body.template in (*NCDC_TEMPLATES, "free") else None
    if body.kind == "document" and body.format not in DOC_FORMATS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose Word, PDF, Excel or PowerPoint")
    if body.kind == "image":
        from .. import imagegen

        if not imagegen.available():
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Picture generation is not installed on this server")
    # One CPU server for the whole school: one piece of writing at a time, and a limit for students
    # (ai/fair.py). A file is far longer than an answer, so a quarter of the hourly questions.
    if fair.busy(user.id):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, fair.ONE_AT_A_TIME)
    if user.role == Role.student.value and get_settings().student_hourly_limit:
        most = max(3, get_settings().student_hourly_limit // 4)
        made = db.scalar(select(func.count(GeneratedFile.id)).where(
            GeneratedFile.user_id == user.id, GeneratedFile.created_at >= utcnow() - timedelta(hours=1)))
        if (made or 0) >= most:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                f"You have made {most} files in the last hour, the most allowed so everyone gets a "
                                "turn. Please try again a little later.")
    lane = "plan" if ncdc_kind else "question"
    user_id, request = user.id, (read if ncdc_kind else body.prompt).strip()
    llm = get_llm()

    async def events():
        fair.start(user_id)
        try:
            async for ahead in fair.wait(lane):
                yield _sse({"type": "status", "text": f"Many people are using Tusome AI right now: {ahead} ahead of you..."
                            if ahead > 1 else "Many people are using Tusome AI right now: you are next..."})
            try:
                async for e in work():
                    yield e
            finally:
                fair.release(lane)
        finally:
            fair.finish(user_id)

    async def work():
        with new_session() as db:
            me = db.get(User, user_id)
            try:
                if ncdc_kind:
                    yield _sse({"type": "status", "text": NCDC_TEMPLATES[ncdc_kind]})
                    md = ""
                    async for piece in ncdc.make_stream(llm, db, me, ncdc_kind, request):
                        if isinstance(piece, dict):
                            md = piece["replace"]
                            yield _sse({"type": "replace", "text": md})
                        else:
                            md += piece
                            yield _sse({"type": "delta", "text": piece})
                    yield _sse({"type": "status", "text": f"Making the {EXT_LABEL[body.format]} file..."})
                    data, title = build_document(md, body.format, tpl["label"])
                    f = _save(db, me, data, fmt=body.format, kind="document", title=title, template=ncdc_kind,
                              prompt=request, source=md)
                elif body.kind == "document" and body.template in STRUCTURED:
                    st = STRUCTURED[body.template]
                    yield _sse({"type": "status", "text": st["status"]})
                    schema = st["schema"]
                    data_ = await llm.complete_json(
                        [ChatMessage("system", f"{system_prompt(me)}\n\n{st['prompt']}"), ChatMessage("user", request)],
                        schema, max_tokens=3000,
                    )
                    md = st["to_md"](data_)
                    yield _sse({"type": "delta", "text": md})
                    yield _sse({"type": "status", "text": f"Making the {EXT_LABEL[body.format]} file..."})
                    data, title = build_document(md, body.format, tpl["label"])
                    f = _save(db, me, data, fmt=body.format, kind="document", title=title, template=body.template,
                              prompt=request, source=md)
                elif body.kind == "document":
                    yield _sse({"type": "status", "text": "Writing..."})
                    sys = (
                        f"{system_prompt(me)}\n\nYou are writing a document that will be saved as a "
                        f"{EXT_LABEL[body.format]} file. {tpl['guide']} {FORMAT_HINT[body.format]} Write in Markdown: "
                        "# for the title, ## and ### for headings, - for bullets, 1. for numbered lists and | tables |. "
                        "Start directly with the # title; no introduction or closing remarks to the user."
                    )
                    parts: list[str] = []
                    async for piece in llm.stream_chat(
                        [ChatMessage("system", sys), ChatMessage("user", request)], temperature=0.4, max_tokens=2200
                    ):
                        parts.append(piece)
                        yield _sse({"type": "delta", "text": piece})
                    md = "".join(parts).strip()
                    yield _sse({"type": "status", "text": f"Making the {EXT_LABEL[body.format]} file..."})
                    data, title = build_document(md, body.format, tpl["label"])
                    f = _save(db, me, data, fmt=body.format, kind="document", title=title, template=body.template,
                              prompt=request, source=md)
                elif body.kind == "chart":
                    yield _sse({"type": "status", "text": "Reading the data..."})
                    raw = await llm.complete_json(
                        [
                            ChatMessage(
                                "system",
                                "Turn the user's request into chart data: one row per item (for example one row per "
                                "subject or per month) with its number. Use the numbers the user gives exactly. Use one "
                                "series unless the user compares groups (for example two classes or two years); then "
                                "give each row one value per series, in the order of series_names. Choose 'pie' only "
                                "for parts of a whole, 'line' for change over time, otherwise 'bar' ('horizontal_bar' "
                                "for long labels). Give clear axis labels with units.",
                            ),
                            ChatMessage("user", request),
                        ],
                        charts.SCHEMA,
                    )
                    spec = charts.to_spec(raw)
                    estimate = charts.is_estimate(spec, request)
                    note = ("AI estimate: these numbers were not given by you. Check them before use."
                            if estimate else "Made with Tusome AI from the data you gave.")
                    yield _sse({"type": "status", "text": "Drawing the chart..."})
                    data = charts.render(spec, note)
                    f = _save(db, me, data, fmt="png", kind="chart", title=spec.get("title") or "Chart",
                              template=None, prompt=request, source=json.dumps(spec))
                    yield _sse({"type": "chart", "spec": spec, "estimate": estimate})
                else:
                    from .. import imagegen

                    yield _sse({"type": "status", "text": "Drawing the picture (this takes a while on this computer)..."})
                    data = await imagegen.generate(request)
                    f = _save(db, me, data, fmt="png", kind="image", title=request[:80], template=None,
                              prompt=request, source=None)
                yield _sse({"type": "file", "file": _out(f).model_dump()})
            except LLMUnavailable:
                yield _sse({"type": "error", "message": "The AI model is not running. Start it and try again."})
            except ValueError as e:
                yield _sse({"type": "error", "message": str(e)})

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.post("/api/messages/{message_id}/export", response_model=FileOut)
def export_message(message_id: int, body: ExportIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Saves one of the user's AI answers as a Word, PDF, Excel or PowerPoint file."""
    msg = db.scalar(
        select(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Message.id == message_id, Conversation.user_id == user.id, Message.sender == "assistant")
    )
    if msg is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found")
    conv = db.get(Conversation, msg.conversation_id)
    md = msg.content
    if not md.lstrip().startswith("#"):
        # An answer has no title of its own: use the conversation's.
        md = f"# {conv.title if conv else 'Tusome AI answer'}\n\n{md}"
    try:
        data, title = build_document(md, body.format, "Tusome AI answer")
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    f = _save(db, user, data, fmt=body.format, kind="document", title=title, template="answer", prompt=None, source=md)
    return _out(f)


@router.get("/api/files", response_model=list[FileOut])
def my_files(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(GeneratedFile).where(GeneratedFile.user_id == user.id).order_by(GeneratedFile.created_at.desc()).limit(300)
    ).all()
    return [_out(f) for f in rows]


@router.get("/api/files/{file_id}/download")
def download(file_id: int, inline: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = _own_file(db, user, file_id)
    path: Path = FILES_DIR / str(user.id) / f.stored_name
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File is missing on the server")
    return FileResponse(
        path,
        media_type=MIME[f.format],
        filename=_safe_name(f.title, f.format),
        content_disposition_type="inline" if inline else "attachment",
    )


@router.post("/api/files/{file_id}/convert", response_model=FileOut)
def convert(file_id: int, body: ConvertIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The same document in another format, rebuilt from its saved text."""
    f = _own_file(db, user, file_id)
    if f.kind != "document" or not f.source:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only documents can be converted")
    data, title = build_document(f.source, body.format, f.title)
    nf = _save(db, user, data, fmt=body.format, kind="document", title=f.title, template=f.template, prompt=f.prompt, source=f.source)
    return _out(nf)


@router.delete("/api/files/{file_id}", status_code=204)
def delete_file(file_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = _own_file(db, user, file_id)
    (FILES_DIR / str(user.id) / f.stored_name).unlink(missing_ok=True)
    db.delete(f)
    db.commit()
