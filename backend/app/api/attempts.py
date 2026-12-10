"""Attempt lifecycle endpoints: start, inspect, submit."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user
from app.db.models import User
from app.db.schemas import (
    AttemptResponse,
    AttemptStartResponse,
    QuestionResponse,
    ResultResponse,
)
from app.services.attempt_service import (
    AttemptError,
    AttemptExpiredError,
    AttemptNotFoundError,
    NoAccessToAttemptError,
    build_attempt_response,
    get_attempt_for_user,
    remaining_seconds,
    start_attempt,
)
from app.services.exam_service import ExamNotFoundError, get_exam
from app.services.result_service import result_service

router = APIRouter(tags=["Attempts"])

logger = logging.getLogger(__name__)


def _start_response(attempt) -> AttemptStartResponse:
    exam = attempt.exam
    return AttemptStartResponse(
        id=attempt.id,
        exam_id=attempt.exam_id,
        user_id=attempt.user_id,
        started_at=attempt.started_at,
        status=attempt.status,
        expires_at=attempt.expires_at,
        duration_seconds=attempt.duration_seconds,
        total_marks=exam.total_marks if exam else 0.0,
        question_count=len(exam.questions) if exam else 0,
    )


@router.post("/exams/{exam_id}/start", response_model=AttemptStartResponse)
def start_exam_attempt(
    exam_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Start (or resume) an attempt for the authenticated candidate."""
    try:
        exam = get_exam(db, exam_id)
    except ExamNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    attempt = start_attempt(db, user=current_user, exam=exam)
    logger.info("Attempt %s started for user %s on exam %s", attempt.id, current_user.id, exam_id)
    return _start_response(attempt)


@router.get("/attempts/{attempt_id}", response_model=AttemptResponse)
def get_attempt_status(
    attempt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return attempt status, server-side deadline and remaining time."""
    try:
        attempt = get_attempt_for_user(db, current_user, attempt_id)
    except AttemptNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except NoAccessToAttemptError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return build_attempt_response(attempt)


@router.get("/attempts/{attempt_id}/questions", response_model=list[QuestionResponse])
def attempt_questions(
    attempt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Questions for an attempt. Reference answers are hidden for candidates."""
    try:
        attempt = get_attempt_for_user(db, current_user, attempt_id)
    except AttemptNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except NoAccessToAttemptError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    include_reference = current_user.role == "admin"
    for q in attempt.exam.questions:
        q._include_reference = include_reference
    return [
        QuestionResponse(
            id=q.id,
            exam_id=q.exam_id,
            question_text=q.question_text,
            reference_answer=q.reference_answer if include_reference else "",
            marks=q.marks,
            question_type=q.question_type,
            created_at=q.created_at,
        )
        for q in attempt.exam.questions
    ]


@router.post("/attempts/{attempt_id}/submit", response_model=ResultResponse)
def submit_attempt(
    attempt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Submit the attempt: evaluate all answers, compute the result.

    Runs the evaluation pipeline synchronously (sufficient for local
    deployment; a background worker can adopt this in production).
    """
    try:
        attempt = get_attempt_for_user(db, current_user, attempt_id)
    except AttemptNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except NoAccessToAttemptError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    if attempt.status not in ("in_progress", "expired"):
        # already submitted -> return existing result
        if attempt.result is not None:
            return result_service.compose_result_response(db, attempt)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Attempt already submitted.")

    force_expired = attempt.is_expired
    try:
        result_service.submit_attempt(db, attempt, force_expired=force_expired)
    except AttemptExpiredError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    logger.info(
        "Attempt %s submitted (user=%s, expired=%s)", attempt.id, current_user.id, force_expired
    )
    return result_service.compose_result_response(db, attempt)