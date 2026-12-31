from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Role(str, Enum):
    student = "student"
    teacher = "teacher"
    hod = "hod"
    admin = "admin"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(160))
    role: Mapped[str] = mapped_column(String(20), index=True)
    password_hash: Mapped[str] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Bumped on password change or deactivation; tokens carrying an older
    # value stop working at once.
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    # Accounts that sign in through Tusome: "tusome:<school>:<role>:<id>" (ids are only
    # unique per role table and per school in Tusome, so all three are needed).
    external_id: Mapped[str | None] = mapped_column(String(120), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    conversations: Mapped[list["Conversation"]] = relationship(back_populates="user")

    @property
    def from_tusome(self) -> bool:
        """Signs in through Tusome: there is no password here to change."""
        return self.external_id is not None

    @property
    def can_dashboard(self) -> bool:
        """The AI Dashboard (library, training, models) is for the Tusome team: admins who come from
        Tusome's developer portal (role dev_admin in the pass) or Tusome AI's own admin logins. A
        school's admins keep Busara chat but not the dashboard."""
        if self.role != Role.admin.value:
            return False
        return self.external_id is None or self.external_id.startswith("tusome:devportal:dev_admin:")


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="New conversation")
    # "chat" (Assistant page) or "note" (tutor and lessons in the notes reader);
    # the Assistant sidebar lists only chats.
    kind: Mapped[str] = mapped_column(String(10), default="chat", index=True)
    # Which assistant this chat belongs to (akili, hekima, kiongozi, busara).
    assistant: Mapped[str] = mapped_column(String(20), default="akili", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="conversations")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="Message.id"
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    sender: Mapped[str] = mapped_column(String(20))  # "user" | "assistant"
    content: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Hidden context sent to the model with this message (the note passage
    # around a selection). Not shown in the chat, kept for follow-ups.
    context: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class Document(Base):
    """A note the user reads in the reader. Private to its owner until a
    teacher, HOD or admin publishes it."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str | None] = mapped_column(String(80), nullable=True)
    class_level: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source: Mapped[str] = mapped_column(String(20))  # "pdf" | "text"
    # [{"page": int, "text": str}, ...] in reading order
    paragraphs: Mapped[list] = mapped_column(JSON, default=list)
    published: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    # Set for notes imported from Tusome: "enote:<topic id>". Imported notes are
    # refreshed or removed by the next import, never edited here.
    external_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CurriculumTopic(Base):
    """The school curriculum, imported from Tusome (one row per subject, class,
    term and topic). Used by the scheme-of-work planner and for context."""

    __tablename__ = "curriculum_topics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject: Mapped[str] = mapped_column(String(100), index=True)
    subject_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    class_level: Mapped[str] = mapped_column(String(40), index=True)
    term: Mapped[str | None] = mapped_column(String(40), nullable=True)
    theme: Mapped[str | None] = mapped_column(String(255), nullable=True)
    topic: Mapped[str] = mapped_column(String(255))
    competence: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_ids: Mapped[str] = mapped_column(String(255))  # Tusome row ids, comma separated
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Attachment(Base):
    """A file a user attached to a chat message; only its text is kept."""

    __tablename__ = "attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GeneratedFile(Base):
    """A file Tusome AI made for a user (document, spreadsheet, slides, chart,
    picture). Private to its owner."""

    __tablename__ = "generated_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    format: Mapped[str] = mapped_column(String(10))  # docx | pdf | xlsx | pptx | png
    kind: Mapped[str] = mapped_column(String(20))  # document | chart | image
    template: Mapped[str | None] = mapped_column(String(40), nullable=True)
    title: Mapped[str] = mapped_column(String(200))
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    # What the file was built from (Markdown or chart JSON), so it can be
    # rebuilt in another format without asking the model again.
    source: Mapped[str | None] = mapped_column(Text, nullable=True)
    stored_name: Mapped[str] = mapped_column(String(80))
    size: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Feedback(Base):
    """A user's rating of one AI answer. Shared with reviewers on purpose by
    the user; approved items become fine-tuning examples."""

    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    rating: Mapped[int] = mapped_column(Integer)  # 1 good, -1 bad
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    better_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    # new -> approved (goes into training data) | rejected
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class PageExplanation(Base):
    """A saved "AI Explainer" answer for one eNote page, shared by everyone who presses the
    button on that page: written once (live by the first reader, or ahead of time by
    scripts/prepare_explanations.py), then served instantly. `content_hash` is taken from the
    page's text in Tusome and the prompt version, so a page a teacher edits is explained again.
    Written without anyone's name, so it is safe to share."""

    __tablename__ = "page_explanations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # "enote:<school>:<page id>:<assistant>"
    key: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    answer: Mapped[str] = mapped_column(Text)
    hits: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SchoolFact(Base):
    """One card of public information about the school (from its own website: the about pages,
    fee structures, term programmes, staff roles, clubs, news). Tusome AI answers questions about
    the school from these, never from memory. Filled by scripts/import_school_site.py."""

    __tablename__ = "school_facts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)  # about | document | staff | club | news ...
    title: Mapped[str] = mapped_column(String(255))
    text: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AiModel(Base):
    """A model people can choose under the message box (Swift, Classic, Scholar). Admins rename,
    describe, switch on or off and pick the default on the dashboard. `model` is the name the model
    server knows it by (a section of models/presets.ini when llama-server runs as a router)."""

    __tablename__ = "ai_models"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(String(200), default="")
    model: Mapped[str] = mapped_column(String(120))
    base_url: Mapped[str | None] = mapped_column(String(300), nullable=True)  # empty: LLM_BASE_URL
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    sort: Mapped[int] = mapped_column(Integer, default=0)


class KnowledgeDoc(Base):
    """A file an admin added to the Tusome AI library (PDF, Word, Excel, PowerPoint, text). Its text
    is cut into pieces the assistants read before answering; the file itself stays in storage."""

    __tablename__ = "knowledge_docs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    filename: Mapped[str] = mapped_column(String(255))
    stored: Mapped[str] = mapped_column(String(300))  # path under storage/knowledge
    size: Mapped[int] = mapped_column(Integer, default=0)
    audience: Mapped[str] = mapped_column(String(20), default="everyone")  # everyone | staff
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    state: Mapped[str] = mapped_column(String(20), default="reading")  # reading | ready | failed
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    chars: Mapped[int] = mapped_column(Integer, default=0)
    pieces: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(String(300), default="")
    added_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class KnowledgeChunk(Base):
    """One piece of a library file's text (a section, a few pages, or some rows of a sheet)."""

    __tablename__ = "knowledge_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doc_id: Mapped[int] = mapped_column(ForeignKey("knowledge_docs.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    heading: Mapped[str] = mapped_column(String(300), default="")
    text: Mapped[str] = mapped_column(Text)
    # What the piece means, as numbers (float32, from the search model), set by Train on the dashboard.
    # Empty until trained: the piece is still found by its words.
    vector: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)


class FinetuneExample(Base):
    """One question with its answer for fine-tuning a model on the school (app/ai/finetune.py): made
    from a taught answer or written from a library piece by the model, then checked by an admin."""

    __tablename__ = "finetune_examples"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question: Mapped[str] = mapped_column(String(500))
    answer: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20))  # taught | library | staff | admin
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_title: Mapped[str] = mapped_column(String(300), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FinetuneRun(Base):
    """A fine-tuning run: preparing examples, or training a new model file from the original."""

    __tablename__ = "finetune_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), default="train")  # prepare | train
    state: Mapped[str] = mapped_column(String(20), default="running")  # running | done | failed | stopped
    stage: Mapped[str] = mapped_column(String(20), default="")
    base: Mapped[str] = mapped_column(String(40), default="swift")
    examples: Mapped[int] = mapped_column(Integer, default=0)
    epochs: Mapped[int] = mapped_column(Integer, default=0)
    step: Mapped[int] = mapped_column(Integer, default=0)
    total_steps: Mapped[int] = mapped_column(Integer, default=0)
    loss: Mapped[float | None] = mapped_column(nullable=True)
    first_loss: Mapped[float | None] = mapped_column(nullable=True)
    seconds_left: Mapped[int | None] = mapped_column(Integer, nullable=True)
    out_file: Mapped[str | None] = mapped_column(String(300), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=False)  # the trained model people can choose
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Pronunciation(Base):
    """How the voice should say a word: "ST" said as "Saint". Only the sound changes; the text
    shown on screen stays as written (app/ai/pronounce.py)."""

    __tablename__ = "pronunciations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    written: Mapped[str] = mapped_column(String(80), unique=True)
    spoken: Mapped[str] = mapped_column(String(200))
    match_case: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    added_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TaughtAnswer(Base):
    """A question with the exact answer an admin wants given. A question asked the same way gets
    this answer word for word; one asked about the same thing gets it as material."""

    __tablename__ = "taught_answers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question: Mapped[str] = mapped_column(String(500))
    answer: Mapped[str] = mapped_column(Text)
    audience: Mapped[str] = mapped_column(String(20), default="everyone")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    doc_id: Mapped[int | None] = mapped_column(ForeignKey("knowledge_docs.id", ondelete="CASCADE"), nullable=True)
    added_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TrainingRun(Base):
    """One press of Train on the dashboard: the search model reads every untrained library piece."""

    __tablename__ = "training_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    state: Mapped[str] = mapped_column(String(20), default="running")  # running | done | failed
    full: Mapped[bool] = mapped_column(Boolean, default=False)  # every piece again, not only new ones
    total: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[int] = mapped_column(Integer, default=0)
    files: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    started_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PlanLayout(Base):
    """A teacher's own layout for schemes of work or lesson plans, changed by asking in the chat
    ("add an assessment column", "remove the remarks column"). Without one, the school's layout."""

    __tablename__ = "plan_layouts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # scheme_of_work | lesson_plan
    data: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
