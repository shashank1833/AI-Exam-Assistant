"""Answer endpoints: save (autosave-safe upsert), update, list."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user
from app.core.config import get_settings
from app.core.rate_limiter import RateLimit
from app.db.models import Attempt, User
from app.db.schemas import AnswerResponse, AnswerSave, AnswerUpdate
from app.services.attempt_service import (
    AnswerForbiddenError,
    AttemptError,
    AttemptExpiredError,
    AttemptNotFoundError,
    AttemptNotActiveError,
    NoAccessToAttemptError,
    QuestionNotInExamError,
    get_answer_by_id_for_user,
    get_attempt_for_user,
    list_answers_for_attempt,
    save_answer,
)
from app.utils.validators import assert_answer_length

router = APIRouter(tags=["Answers"])


def _handle_attempt_exc(exc: Exception) -> None:
    if isinstance(exc, AttemptNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, NoAccessToAttemptError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if isinstance(exc, QuestionNotInExamError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if isinstance(exc, AttemptExpiredError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, AttemptNotActiveError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, AnswerForbiddenError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if isinstance(exc, AttemptError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post(
    "/attempts/{attempt_id}/answers",
    response_model=AnswerResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(RateLimit(times=get_settings().RATE_LIMIT_ANSWERS_PER_MINUTE, seconds=60, scope="answers:save"))],
)
def save_or_update_answer(
    attempt_id: int,
    payload: AnswerSave,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Save an answer (creates or updates; idempotent so autosave is safe)."""
    try:
        assert_answer_length(payload.answer_text)
        attempt = get_attempt_for_user(db, current_user, attempt_id)
        answer = save_answer(
            db,
            attempt=attempt,
            question_id=payload.question_id,
            answer_text=payload.answer_text,
            answer_source=payload.answer_source,
        )
    except (AttemptError, ValueError) as exc:
        _handle_attempt_exc(exc) if isinstance(exc, AttemptError) else None
        if isinstance(exc, ValueError):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AnswerResponse.model_validate(answer)


@router.put("/answers/{answer_id}", response_model=AnswerResponse)
def update_answer(
    answer_id: int,
    payload: AnswerUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update an existing answer's text/source. Only the owner (or an admin)."""
    try:
        assert_answer_length(payload.answer_text)
        answer = get_answer_by_id_for_user(db, current_user, answer_id)
        attempt = db.get(Attempt, answer.attempt_id)
    except (AttemptError, ValueError) as exc:
        if isinstance(exc, ValueError):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        _handle_attempt_exc(exc) if isinstance(exc, NoAccessToAttemptError) else None
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    answer.answer_text = payload.answer_text
    answer.answer_source = payload.answer_source
    db.commit()
    db.refresh(answer)
    return AnswerResponse.model_validate(answer)


@router.get("/attempts/{attempt_id}/answers", response_model=list[AnswerResponse])
def list_answers(
    attempt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        attempt = get_attempt_for_user(db, current_user, attempt_id)
        answers = list_answers_for_attempt(db, attempt)
    except AttemptNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except NoAccessToAttemptError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return [AnswerResponse.model_validate(a) for a in answers]