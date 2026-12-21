"""Exam management endpoints (writes gated to administrators)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user, require_admin
from app.core.logging import audit_event
from app.db.models import Exam, User
from app.db.schemas import (
    ExamCreate,
    ExamResponse,
    ExamUpdate,
    exam_response,
)
from app.services.exam_service import (
    ExamLockedError,
    ExamNotFoundError,
    create_exam,
    delete_exam,
    get_exam,
    list_exams,
    update_exam,
)

router = APIRouter(prefix="/exams", tags=["Exams"])


@router.get("", response_model=list[ExamResponse])
def list_all_exams(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    """List all available exams (candidates see the dashboard grid)."""
    return [exam_response(e) for e in list_exams(db)]


@router.post("", response_model=ExamResponse, status_code=status.HTTP_201_CREATED)
def create_new_exam(
    payload: ExamCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Create an exam (admin only)."""
    exam = create_exam(
        db,
        admin=admin,
        title=payload.title,
        description=payload.description,
        duration_minutes=payload.duration_minutes,
        total_marks=payload.total_marks,
    )
    return exam_response(exam)


@router.get("/{exam_id}", response_model=ExamResponse)
def get_exam_by_id(
    exam_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        exam = get_exam(db, exam_id)
    except ExamNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return exam_response(exam)


@router.put("/{exam_id}", response_model=ExamResponse)
def update_exam_by_id(
    exam_id: int,
    payload: ExamUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Update exam metadata (admin only)."""
    try:
        exam = get_exam(db, exam_id)
    except ExamNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    try:
        updated = update_exam(db, exam, data=payload.model_dump(exclude_unset=True))
    except ExamLockedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return exam_response(updated)


@router.delete("/{exam_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_exam_by_id(
    exam_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Delete an exam and its questions (admin only)."""
    try:
        exam = get_exam(db, exam_id)
    except ExamNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    try:
        delete_exam(db, exam)
    except ExamLockedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    audit_event(
        "admin.exam.delete",
        actor_id=admin.id,
        actor_email=admin.email,
        target=f"exam:{exam_id}",
    )