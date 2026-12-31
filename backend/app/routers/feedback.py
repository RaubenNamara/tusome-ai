"""Feedback on AI answers, review, and the fine-tuning dataset export.

Rating an answer shares that one question and answer with reviewers (the
UI says so). Approved items become training examples; the better answer a
reviewer or the user wrote replaces the model's answer in the example."""

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Conversation, Feedback, Message, Role, User, utcnow
from ..prompts import system_prompt
from ..security import audit, current_user, require_roles, same_school, tusome_team

router = APIRouter(tags=["feedback"])
reviewers = require_roles(Role.admin, Role.hod)


class FeedbackIn(BaseModel):
    rating: int = Field(ge=-1, le=1)
    comment: str | None = Field(default=None, max_length=2000)
    better_answer: str | None = Field(default=None, max_length=8000)


class ReviewIn(BaseModel):
    status: str = Field(pattern="^(new|approved|rejected)$")
    better_answer: str | None = Field(default=None, max_length=8000)


class ReviewItem(BaseModel):
    id: int
    rating: int
    comment: str | None
    better_answer: str | None
    status: str
    created_at: datetime
    asker_role: str
    question: str
    context: str | None
    answer: str


def _question_for(db: Session, answer: Message) -> Message | None:
    return db.scalar(
        select(Message)
        .where(Message.conversation_id == answer.conversation_id, Message.id < answer.id, Message.sender == "user")
        .order_by(Message.id.desc())
    )


@router.post("/api/messages/{message_id}/feedback", status_code=204)
def give_feedback(
    message_id: int, body: FeedbackIn, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    if body.rating == 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Rating must be 1 or -1")
    msg = db.scalar(
        select(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Message.id == message_id, Conversation.user_id == user.id, Message.sender == "assistant")
    )
    if msg is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found")
    fb = db.scalar(select(Feedback).where(Feedback.message_id == msg.id, Feedback.user_id == user.id))
    if fb is None:
        fb = Feedback(message_id=msg.id, user_id=user.id, rating=body.rating)
        db.add(fb)
    fb.rating = body.rating
    fb.comment = (body.comment or "").strip() or None
    fb.better_answer = (body.better_answer or "").strip() or None
    fb.status = "new"
    fb.updated_at = utcnow()
    db.commit()


@router.delete("/api/messages/{message_id}/feedback", status_code=204)
def remove_feedback(message_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    fb = db.scalar(select(Feedback).where(Feedback.message_id == message_id, Feedback.user_id == user.id))
    if fb is not None:
        db.delete(fb)
        db.commit()


@router.get("/api/review/feedback", response_model=list[ReviewItem])
def review_list(
    state: str = Query("new", pattern="^(new|approved|rejected|all)$"),
    reviewer: User = Depends(reviewers),
    db: Session = Depends(get_db),
):
    q = (
        select(Feedback, Message, User)
        .join(Message, Message.id == Feedback.message_id)
        .join(User, User.id == Feedback.user_id)
        .where(same_school(reviewer))
        .order_by(Feedback.updated_at.desc())
        .limit(300)
    )
    if state != "all":
        q = q.where(Feedback.status == state)
    items = []
    for fb, answer, asker in db.execute(q).all():
        question = _question_for(db, answer)
        items.append(
            ReviewItem(
                id=fb.id,
                rating=fb.rating,
                comment=fb.comment,
                better_answer=fb.better_answer,
                status=fb.status,
                created_at=fb.created_at,
                asker_role=asker.role,
                question=question.content if question else "",
                context=question.context if question else None,
                answer=answer.content,
            )
        )
    return items


@router.patch("/api/review/feedback/{feedback_id}", status_code=204)
def review(
    feedback_id: int,
    body: ReviewIn,
    request: Request,
    reviewer: User = Depends(reviewers),
    db: Session = Depends(get_db),
):
    fb = db.scalar(select(Feedback).join(User, User.id == Feedback.user_id)
                   .where(Feedback.id == feedback_id, same_school(reviewer)))
    if fb is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Feedback not found")
    if body.better_answer is not None:
        fb.better_answer = body.better_answer.strip() or None
    if body.status == "approved" and fb.rating < 0 and not fb.better_answer:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "A poor answer needs a corrected answer before it can be used for training"
        )
    fb.status = body.status
    fb.reviewed_by = reviewer.id
    fb.updated_at = utcnow()
    audit(db, "feedback_reviewed", reviewer, request, feedback_id=fb.id, status=fb.status)
    db.commit()


@router.get("/api/review/training-export")
def training_export(request: Request, admin: User = Depends(tusome_team), db: Session = Depends(get_db)):
    """Approved examples as chat-format JSONL, ready for LoRA fine-tuning."""
    lines = []
    rows = db.execute(
        select(Feedback, Message, User)
        .join(Message, Message.id == Feedback.message_id)
        .join(User, User.id == Feedback.user_id)
        .where(Feedback.status == "approved")
        .order_by(Feedback.id)
    ).all()
    for fb, answer, asker in rows:
        question = _question_for(db, answer)
        if question is None:
            continue
        user_text = f"{question.context}\n\n{question.content}" if question.context else question.content
        lines.append(
            json.dumps(
                {
                    "messages": [
                        # Name-free system prompt: training data carries no personal details.
                        {"role": "system", "content": system_prompt(User(role=asker.role, full_name=""))},
                        {"role": "user", "content": user_text},
                        {"role": "assistant", "content": fb.better_answer or answer.content},
                    ],
                    "meta": {"feedback_id": fb.id, "rating": fb.rating, "corrected": bool(fb.better_answer)},
                },
                ensure_ascii=False,
            )
        )
    audit(db, "training_export", admin, request, examples=len(lines))
    db.commit()
    name = f"tusome-ai-training-{datetime.now():%Y%m%d-%H%M}.jsonl"
    return Response(
        "\n".join(lines) + ("\n" if lines else ""),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
