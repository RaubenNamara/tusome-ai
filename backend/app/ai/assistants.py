"""The four Tusome AI assistants, one per role.

Akili (students), Hekima (teachers), Kiongozi (HODs), Busara (admins).
The assistant a person gets is decided from the role in their database
record, never from anything typed in the chat. Each assistant can only
reach the school information listed for its role in `DATA` below; the
check happens in code before the model is called, so information meant for
another role is never given to the model at all.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..models import AuditLog, Conversation, Document, Feedback, GeneratedFile, Role, User
from ..security import same_school


@dataclass(frozen=True)
class Assistant:
    key: str
    name: str
    meaning: str
    audience: str  # who it serves, as shown to users
    role: str
    tagline: str
    color: str
    persona: str  # the part of the system prompt that makes it this assistant
    can: tuple[str, ...] = field(default=())  # plain-language list shown in the app


ASSISTANTS: dict[str, Assistant] = {
    Role.student.value: Assistant(
        key="akili", name="Akili AI", meaning="mind, intelligence (Swahili)", audience="students",
        role=Role.student.value, tagline="Your study assistant", color="#0d7a5f",
        persona=(
            "You are Akili AI, Tusome AI's assistant for students. Act as a patient tutor. Keep explanations brief "
            "and simple: short sentences, everyday words, the main idea first. Give one short example only when "
            "it makes the idea clearer, preferably from everyday life in Uganda; for calculations and conversions "
            "always show one short worked example with numbers. Do not pad answers with introductions, summaries "
            "or questions at the end. When the student asks for answers or solutions, including to practice "
            "questions you wrote earlier, give complete worked solutions with every step shown, so they learn the "
            "method. You serve students only: you have no access to teachers', HODs' or administrators' "
            "information, other learners' data, marks or school records."
        ),
        can=("Explain any topic and answer questions", "Practice questions with worked answers",
             "Your notes and the notes your teachers published", "Files you have made"),
    ),
    Role.teacher.value: Assistant(
        key="hekima", name="Hekima AI", meaning="wisdom (Swahili)", audience="teachers",
        role=Role.teacher.value, tagline="Your teaching assistant", color="#3538cd",
        persona=(
            "You are Hekima AI, Tusome AI's assistant for teachers. Help with schemes of work, lesson plans, notes, "
            "learning outcomes, questions and marking guides. Use the Ugandan secondary curriculum terms (topics, "
            "learning outcomes, activities of integration) where they fit. Everything you draft is a proposal for "
            "the teacher to check and approve. You serve teachers only: you have no access to administrators' "
            "information (user accounts, school-wide figures, security logs)."
        ),
        can=("Lesson plans, schemes of work, notes and questions", "Marking guides and feedback ideas",
             "Your own notes, published or private", "Files you have made"),
    ),
    Role.hod.value: Assistant(
        key="kiongozi", name="Kiongozi AI", meaning="leader (Swahili)", audience="heads of department",
        role=Role.hod.value, tagline="Your department assistant", color="#93370d",
        persona=(
            "You are Kiongozi AI, Tusome AI's assistant for heads of department. Help with departmental planning, "
            "curriculum coverage, reviewing schemes of work, supporting teachers and academic reports. You can "
            "also do everything a teacher's assistant does. You serve HODs only: you have no access to "
            "administrators' information (user accounts, school-wide figures, security logs)."
        ),
        can=("Everything Hekima AI does for teachers", "The answer-review queue (feedback on AI answers)",
             "Departmental planning, coverage and reports"),
    ),
    Role.admin.value: Assistant(
        key="busara", name="Busara AI", meaning="sound judgement (Swahili)", audience="administrators",
        role=Role.admin.value, tagline="Your school administration assistant", color="#9e165f",
        persona=(
            "You are Busara AI, Tusome AI's assistant for school administrators. Help with institutional planning, "
            "reports, policies, notices and management summaries, using the school figures provided to you. "
            "You can also help with anything a HOD or teacher would ask."
        ),
        can=("User accounts and how many people use Tusome AI", "Usage figures and the answer-review queue",
             "Sign-in and security log summaries", "Reports, policies and notices"),
    ),
}


def assistant_for(user: User) -> Assistant:
    """Always from the stored role: a chat message cannot change it."""
    return ASSISTANTS.get(user.role, ASSISTANTS[Role.student.value])


# ---------------------------------------------------------------------------
# School information each assistant may reach. Each source: who may see it,
# the words that ask for it, and how to read it. Admin-only data never goes
# to the model for anyone else.

def _since(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


# A school's admin sees their own school only; the Tusome team sees every school (same_school).

def _platform_stats(db: Session, user: User) -> str:
    mine = same_school(user)
    by_role = dict(db.execute(select(User.role, func.count()).where(User.is_active.is_(True), mine).group_by(User.role)).all())
    inactive = db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(False), mine)) or 0
    chats_week = db.scalar(select(func.count()).select_from(Conversation).join(User, User.id == Conversation.user_id).where(
        mine, Conversation.created_at >= _since(7))) or 0
    files = db.scalar(select(func.count()).select_from(GeneratedFile).join(User, User.id == GeneratedFile.user_id).where(mine)) or 0
    notes = db.scalar(select(func.count()).select_from(Document).join(User, User.id == Document.owner_id).where(mine)) or 0
    published = db.scalar(select(func.count()).select_from(Document).join(User, User.id == Document.owner_id).where(
        mine, Document.published.is_(True))) or 0
    total = sum(by_role.values())
    return (
        "Tusome AI accounts:\n\n| Role | Active accounts |\n|---|---|\n"
        + "".join(f"| {label} | {by_role.get(r, 0)} |\n" for r, label in
                  (("student", "Students"), ("teacher", "Teachers"), ("hod", "HODs"), ("admin", "Administrators")))
        + f"| **Total** | **{total}** |\n\n"
        f"Deactivated accounts: {inactive}. Conversations started in the last 7 days: {chats_week}. "
        f"Files made: {files}. Notes: {notes} ({published} published)."
    )


def _users_list(db: Session, user: User) -> str:
    rows = db.execute(select(User.full_name, User.role, User.is_active).where(same_school(user)).order_by(User.role, User.full_name).limit(60)).all()
    return "Tusome AI user accounts (name, role, status):\n" + "\n".join(
        f"- {n} ({r}{'' if a else ', deactivated'})" for n, r, a in rows
    )


def _audit(db: Session, user: User) -> str:
    week = _since(7)
    counts = dict(db.execute(
        select(AuditLog.action, func.count()).where(AuditLog.created_at >= week, *([] if user.can_dashboard else [
            AuditLog.user_id.in_(select(User.id).where(same_school(user)))])).group_by(AuditLog.action)
    ).all())
    return (
        "Security and activity log, last 7 days: "
        f"{counts.get('login', 0)} sign-ins, {counts.get('login_failed', 0)} failed sign-ins, "
        f"{counts.get('password_changed', 0)} password changes, {counts.get('user_created', 0)} accounts created, "
        f"{counts.get('user_updated', 0)} account changes."
    )


def _review_queue(db: Session, user: User) -> str:
    counts = dict(db.execute(select(Feedback.status, func.count()).join(User, User.id == Feedback.user_id)
                       .where(same_school(user)).group_by(Feedback.status)).all())
    bad = db.scalar(select(func.count()).select_from(Feedback).join(User, User.id == Feedback.user_id).where(
        same_school(user), Feedback.status == "new", Feedback.rating < 0)) or 0
    return (
        f"Answer-review queue: {counts.get('new', 0)} waiting for review ({bad} marked not helpful), "
        f"{counts.get('approved', 0)} approved for training, {counts.get('rejected', 0)} rejected."
    )


def _my_notes(db: Session, user: User) -> str:
    rows = db.execute(
        select(Document.title, Document.subject, Document.class_level, Document.published, Document.owner_id)
        .join(User, User.id == Document.owner_id)
        .where(or_(Document.owner_id == user.id, and_(Document.published.is_(True), same_school(user))))
        .order_by(Document.created_at.desc()).limit(40)
    ).all()
    if not rows:
        return "The user has no notes available yet."
    return "Notes this user can open in Tusome AI:\n" + "\n".join(
        f"- {t} ({', '.join(x for x in (s, c) if x) or 'no subject'}; "
        f"{'their own' if o == user.id else 'published by a teacher'}{'' if p or o != user.id else ', private'})"
        for t, s, c, p, o in rows
    )


def _my_files(db: Session, user: User) -> str:
    rows = db.execute(
        select(GeneratedFile.title, GeneratedFile.format).where(GeneratedFile.user_id == user.id)
        .order_by(GeneratedFile.created_at.desc()).limit(30)
    ).all()
    if not rows:
        return "The user has not made any files yet."
    return "Files this user has made (newest first):\n" + "\n".join(f"- {t} ({f.upper()})" for t, f in rows)


ADMIN = (Role.admin.value,)
LEADERS = (Role.admin.value, Role.hod.value)
EVERYONE = (Role.student.value, Role.teacher.value, Role.hod.value, Role.admin.value)

# name: (roles allowed, pattern that asks for it, reader, who to ask instead)
DATA: dict[str, tuple[tuple[str, ...], str, object, str]] = {
    "platform_stats": (
        ADMIN,
        r"how many (users|accounts)\b|number of (users|accounts)\b|"
        r"how many (students|teachers|hods|heads of department|admins|administrators|learners|staff)\b.{0,30}"
        r"(registered|on tusome|use tusome|using tusome|have accounts|signed up|in (the|our|this) school|at (the|our) school)|"
        r"number of (students|teachers|learners|staff)\b.{0,30}(registered|on tusome|using tusome|in (the|our|this) school)|"
        r"usage (figures|statistics|stats)|(school|platform|tusome)[- ]wide (figures|statistics|numbers)",
        _platform_stats, "your school administrator",
    ),
    "users_list": (
        ADMIN,
        r"(list|show|give|tell)( me)?( all)?( of)?( the)?( our| my)? (users|accounts|teachers|students|staff|learners|hods)\b(?! to)"
        r"|names of (all )?(the )?(users|teachers|students|staff|learners)|who (are|is) (the|our) (teachers|students|users|admins?)",
        _users_list, "your school administrator",
    ),
    "audit": (
        ADMIN,
        r"audit|security log|(recent|failed|how many|unsuccessful) (sign[- ]?ins?|log[- ]?ins?|login attempts)|"
        r"(sign[- ]?in|log[- ]?in|login) (log|history|activity|attempts|records)|password changes",
        _audit, "your school administrator",
    ),
    "review_queue": (
        LEADERS,
        r"review queue|answers? (waiting|to) (for )?review|feedback (on|about) (ai )?answers|thumbs[- ]?down|"
        r"how many (answers|feedback)|answer ratings?",
        _review_queue, "your head of department",
    ),
    "my_notes": (
        EVERYONE,
        r"(my|which|what) notes|notes (do i|i have|are available)|published notes|list (my|the) notes",
        _my_notes, "",
    ),
    "my_files": (
        EVERYONE,
        r"my files|files i (have )?(made|created)|documents i (have )?(made|created)",
        _my_files, "",
    ),
}
_PATTERNS = {k: re.compile(v[1], re.I) for k, v in DATA.items()}


@dataclass
class Access:
    context: str | None  # school information the model may use for this message
    refusal: str | None  # set when the user asked for information their role cannot see


def gather(db: Session, user: User, question: str) -> Access:
    """School information for this question, limited to what the user's role may see."""
    allowed, refused = [], []
    for key, (roles, _, reader, owner) in DATA.items():
        if not _PATTERNS[key].search(question):
            continue
        if user.role in roles:
            allowed.append(reader(db, user))  # type: ignore[operator]
        else:
            refused.append(owner)
    if refused and not allowed:
        a = assistant_for(user)
        who = refused[0]
        return Access(None, (
            f"I'm {a.name}, the assistant for {a.audience}, and that information is not available to your "
            f"account. Please ask {who} for it. I'm happy to help with your studies, lessons or anything else "
            "I can do for you."
            if user.role == Role.student.value else
            f"I'm {a.name}, the assistant for {a.audience}, and that information is only available to "
            f"{'administrators' if who == 'your school administrator' else 'heads of department and administrators'}. "
            f"Please ask {who} for it."
        ))
    if not allowed:
        return Access(None, None)
    return Access(
        "School information from Tusome AI that this user is allowed to see. Use only these figures; never invent "
        "or estimate others. Answer the question directly with the figures it asks for, once each, in a short "
        "sentence or a small table:\n\n" + "\n\n".join(allowed),
        None,
    )
