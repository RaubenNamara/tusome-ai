from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal: sessionmaker[Session] | None = None


def configure(url: str | None = None) -> None:
    """Create the engine. Tests call this with their own URL first."""
    global _engine, _SessionLocal
    url = url or get_settings().database_url
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs = {"connect_args": {"check_same_thread": False}}
        # One shared connection only for an in-memory database (the tests): a database file
        # (local development) gets a connection per request, or requests made at the same time fail.
        if ":memory:" in url or url in ("sqlite://", "sqlite:///"):
            from sqlalchemy.pool import StaticPool

            kwargs["poolclass"] = StaticPool
    _engine = create_engine(url, **kwargs)
    _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)


def engine():
    if _engine is None:
        configure()
    return _engine


def new_session() -> Session:
    if _SessionLocal is None:
        configure()
    return _SessionLocal()


def get_db() -> Iterator[Session]:
    db = new_session()
    try:
        yield db
    finally:
        db.close()


def create_tables() -> None:
    from . import models  # noqa: F401  (registers the tables)

    Base.metadata.create_all(engine())
    # Columns added after a table first existed (create_all never alters).
    # Replaced by numbered migrations before the first production deploy.
    from sqlalchemy import inspect, text

    eng = engine()
    cols = {c["name"] for c in inspect(eng).get_columns("messages")}
    if "context" not in cols:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE messages ADD COLUMN context TEXT"))
    user_cols = {c["name"] for c in inspect(eng).get_columns("users")}
    if "external_id" not in user_cols:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE users ADD COLUMN external_id VARCHAR(120)"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_users_external_id ON users (external_id)"))
    doc_cols = {c["name"] for c in inspect(eng).get_columns("documents")}
    if "external_id" not in doc_cols:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE documents ADD COLUMN external_id VARCHAR(40)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_documents_external_id ON documents (external_id)"))
    chunk_cols = {c["name"] for c in inspect(eng).get_columns("knowledge_chunks")}
    if "vector" not in chunk_cols:
        with eng.begin() as conn:
            kind = "BYTEA" if eng.dialect.name == "postgresql" else "BLOB"
            conn.execute(text(f"ALTER TABLE knowledge_chunks ADD COLUMN vector {kind}"))
    conv_cols = {c["name"] for c in inspect(eng).get_columns("conversations")}
    if "assistant" not in conv_cols:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE conversations ADD COLUMN assistant VARCHAR(20) NOT NULL DEFAULT 'akili'"))
            conn.execute(text(
                "UPDATE conversations SET assistant = CASE (SELECT role FROM users WHERE users.id = conversations.user_id) "
                "WHEN 'teacher' THEN 'hekima' WHEN 'hod' THEN 'kiongozi' WHEN 'admin' THEN 'busara' ELSE 'akili' END"
            ))
    if "kind" not in conv_cols:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE conversations ADD COLUMN kind VARCHAR(10) NOT NULL DEFAULT 'chat'"))
            # Existing tutor and lesson conversations: their messages carry a note passage.
            conn.execute(text(
                "UPDATE conversations SET kind = 'note' WHERE id IN "
                "(SELECT conversation_id FROM messages WHERE context LIKE 'Passage from the note%')"
            ))
