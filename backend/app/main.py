import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .ai import finetune, model_choice, pronounce, school_site
from .db import create_tables, new_session
from .llm import get_llm
from .routers import admin, auth, chat, dashboard, documents, feedback, files, service, speech


@asynccontextmanager
async def lifespan(_: FastAPI):
    create_tables()
    settings = get_settings()
    from sqlalchemy import select

    from .models import KnowledgeDoc

    with new_session() as s:
        model_choice.seed(s)
        pronounce.seed(s)
        finetune.recover(s)  # serves the trained model again, if there is one
        # Library files the API was still reading when it stopped: read them again.
        stuck = list(s.scalars(select(KnowledgeDoc.id).where(KnowledgeDoc.state == "reading")))
    for doc_id in stuck:
        asyncio.get_running_loop().run_in_executor(None, dashboard.read_in_background, doc_id)
    task = None
    if settings.school_site_url and settings.school_refresh_hours > 0:
        # School facts follow the website's live database (its public API) by themselves.
        task = asyncio.create_task(school_site.refresh_forever(settings.school_refresh_hours))
    yield
    if task is not None:
        task.cancel()


app = FastAPI(title="Tusome AI", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(chat.attachments)
app.include_router(admin.router)
app.include_router(documents.router)
app.include_router(documents.tutor_router)
app.include_router(feedback.router)
app.include_router(speech.router)
app.include_router(files.router)
app.include_router(dashboard.router)
app.include_router(service.router)


@app.get("/api/health")
async def health():
    from . import imagegen

    return {"api": "ok", "model": await get_llm().status(), "images": imagegen.available()}
