"""Question management endpoints (writes gated to administrators)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user, require_admin
from app.core.logging import audit_event
from app.db.models import User
from app.db.schemas import QuestionCreate, QuestionResponse, QuestionUpdate
from app.services.exam_service import (
    ExamLockedError,
    ExamNotFoundError,
    QuestionNotFoundError,
    create_question,
    delete_question,
    get_exam,
    get_question,
    list_questions,
    update_question,
)

router = APIRouter(tags=["Questions"])


def _question_response(q) -> QuestionResponse:
    return QuestionResponse(
        id=q.id,
        exam_id=q.exam_id,
        question_text=q.question_text,
        # mask reference answers for candidates at read time
        reference_answer=q.reference_answer if getattr(q, "_include_reference", True) else "",
        marks=q.marks,
        question_type=q.question_type,
        created_at=q.created_at,
    )


@router.get("/exams/{exam_id}/questions", response_model=list[QuestionResponse])
def list_exam_questions(
    exam_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List questions for an exam. Reference answers are masked for candidates."""
    try:
        get_exam(db, exam_id)
        questions = list_questions(db, exam_id)
    except ExamNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    include_reference = current_user.role == "admin"
    for q in questions:
        q._include_reference = include_reference
    return [_question_response(q) for q in questions]


@router.post(
    "/exams/{exam_id}/questions",
    response_model=QuestionResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_question(
    exam_id: int,
    payload: QuestionCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Add a question to an exam (admin only)."""
    try:
        exam = get_exam(db, exam_id)
    except ExamNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    try:
        question = create_question(
            db,
            exam=exam,
            question_text=payload.question_text,
            reference_answer=payload.reference_answer,
            marks=payload.marks,
            question_type=payload.question_type,
        )
    except ExamLockedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _question_response(question)


@router.put("/questions/{question_id}", response_model=QuestionResponse)
def update_existing_question(
    question_id: int,
    payload: QuestionUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Update a question (admin only)."""
    try:
        question = get_question(db, question_id)
    except QuestionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    try:
        updated = update_question(db, question, data=payload.model_dump(exclude_unset=True))
    except ExamLockedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _question_response(updated)


@router.delete("/questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_existing_question(
    question_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Delete a question (admin only)."""
    try:
        question = get_question(db, question_id)
    except QuestionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    try:
        delete_question(db, question)
    except ExamLockedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    audit_event(
        "admin.question.delete",
        actor_id=admin.id,
        actor_email=admin.email,
        target=f"question:{question_id}",
    )