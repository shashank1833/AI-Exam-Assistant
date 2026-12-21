"""Evaluation endpoints: live scoring preview and examiner review."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user, require_admin
from app.core.logging import audit_event
from app.core.rate_limiter import RateLimit
from app.db.models import Evaluation, User
from app.db.schemas import (
    EvaluationDetailResponse,
    EvaluationOverrideRequest,
    EvaluationRequest,
    EvaluationResponse,
)
from app.services.attempt_service import AttemptNotFoundError, get_attempt
from app.services.evaluation_service import (
    EvaluationFailedError,
    evaluation_service,
)

router = APIRouter(tags=["Evaluation"])


@router.post(
    "/evaluation/answer",
    response_model=EvaluationResponse,
    dependencies=[Depends(RateLimit(times=30, seconds=60, scope="evaluation:preview"))],
)
def score_answer(
    payload: EvaluationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Score a single answer immediately (preview; nothing is persisted)."""
    try:
        result, feedback_text, bundle = evaluation_service.evaluate(
            question_text=payload.question_text,
            reference_answer=payload.reference_answer,
            candidate_answer=payload.candidate_answer,
            max_marks=payload.max_marks,
        )
    except EvaluationFailedError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return EvaluationResponse(
        semantic_score=result.semantic_score,
        concept_score=result.concept_score,
        relevance_score=result.relevance_score,
        final_score=result.final_score,
        marks_awarded=result.marks_awarded,
        max_marks=result.max_marks,
        feedback=feedback_text,
        backend=result.backend,
        concepts=result.concepts,
        overridden=False,
    )


@router.get("/evaluation/answer/{answer_id}", response_model=EvaluationDetailResponse)
def get_answer_evaluation(
    answer_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Fetch the stored evaluation for an answer (owner or admin)."""
    evaluation = db.query(Evaluation).filter(Evaluation.answer_id == answer_id).one_or_none()
    if evaluation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation not found.")
    try:
        attempt = get_attempt(db, evaluation.answer.attempt_id)
    except AttemptNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation not found.")
    if attempt.user_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No access to this evaluation.")
    return EvaluationDetailResponse.model_validate(evaluation)


@router.put("/admin/evaluations/{evaluation_id}/override", response_model=EvaluationDetailResponse)
def override_score(
    evaluation_id: int,
    payload: EvaluationOverrideRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Examiner override of an AI score (recorded and reflected in the result)."""
    evaluation = db.get(Evaluation, evaluation_id)
    if evaluation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation not found.")
    try:
        evaluation_service.override_evaluation(
            db, evaluation, marks_awarded=payload.marks_awarded, note=payload.note
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    audit_event(
        "admin.evaluation.override",
        actor_id=admin.id,
        actor_email=admin.email,
        target=f"evaluation:{evaluation_id}",
        detail=f"marks={payload.marks_awarded}",
    )
    db.refresh(evaluation)
    return EvaluationDetailResponse.model_validate(evaluation)