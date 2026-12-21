"""Results and admin review endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user, require_admin
from app.db.models import Answer, Evaluation, MonitoringEvent, User
from app.db.schemas import (
    AdminAttemptDetail,
    AdminEvaluationDetail,
    AdminResultRow,
    AdminStats,
    EvaluationDetailResponse,
    MonitoringEventResponse,
    ResultResponse,
)
from app.services.attempt_service import (
    AttemptNotFoundError,
    NoAccessToAttemptError,
    get_attempt,
    get_attempt_for_user,
)
from app.services.result_service import result_service

router = APIRouter(tags=["Results"])


@router.get("/results/{attempt_id}", response_model=ResultResponse)
def candidate_result(
    attempt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return the final result for an attempt (owner or admin)."""
    try:
        attempt = get_attempt_for_user(db, current_user, attempt_id)
    except AttemptNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except NoAccessToAttemptError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if attempt.result is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This attempt has not been evaluated yet."
        )
    return result_service.compose_result_response(db, attempt)


@router.get("/admin/results", response_model=list[AdminResultRow])
def admin_results(
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Administrator overview of all evaluated attempts."""
    return result_service.admin_overview(db)


@router.get("/admin/stats", response_model=AdminStats)
def admin_stats(
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Administrator dashboard statistics."""
    return AdminStats(**result_service.stats(db))


@router.get("/admin/attempts/{attempt_id}", response_model=AdminAttemptDetail)
def admin_attempt_detail(
    attempt_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Detailed attempt review: answers, reference answers, AI scores,
    feedback and monitoring events."""
    try:
        attempt = get_attempt(db, attempt_id)
    except AttemptNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    evaluations_detail: list[AdminEvaluationDetail] = []
    for question in attempt.exam.questions:
        answer = (
            db.query(Answer)
            .filter(Answer.attempt_id == attempt.id, Answer.question_id == question.id)
            .one_or_none()
        )
        evaluation = (
            db.query(Evaluation).filter(Evaluation.answer_id == answer.id).one_or_none()
            if answer is not None
            else None
        )
        evaluations_detail.append(
            AdminEvaluationDetail(
                question_id=question.id,
                question_text=question.question_text,
                reference_answer=question.reference_answer or "",
                candidate_answer=(answer.answer_text if answer else ""),
                answer_source=(answer.answer_source if answer else "typed"),
                evaluation=(
                    EvaluationDetailResponse.model_validate(evaluation)
                    if evaluation is not None
                    else None
                ),
            )
        )
    events = (
        db.query(MonitoringEvent)
        .filter(MonitoringEvent.attempt_id == attempt.id)
        .order_by(MonitoringEvent.timestamp.asc())
        .all()
    )
    return AdminAttemptDetail(
        attempt_id=attempt.id,
        candidate_name=attempt.candidate.name,
        candidate_email=attempt.candidate.email,
        exam_title=attempt.exam.title if attempt.exam else "",
        started_at=attempt.started_at,
        submitted_at=attempt.submitted_at,
        status=attempt.status,
        total_score=attempt.total_score,
        suspicious_event_count=(attempt.result.suspicious_event_count if attempt.result else len(events)),
        evaluations=evaluations_detail,
        monitoring_events=[MonitoringEventResponse.model_validate(e) for e in events],
    )