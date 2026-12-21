"""Attempt and answer business logic (candidate workflow)."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from app.db.models import Answer, Attempt, Exam, Question, User, utcnow
from app.utils.helpers import clamp


class AttemptError(Exception):
    pass


class AttemptNotFoundError(AttemptError):
    pass


class NoAccessToAttemptError(AttemptError):
    pass


class AttemptNotActiveError(AttemptError):
    pass


class AttemptExpiredError(AttemptError):
    pass


class AnswerForbiddenError(AttemptError):
    pass


class QuestionNotInExamError(AttemptError):
    pass


def start_attempt(db: Session, *, user: User, exam: Exam) -> Attempt:
    active = (
        db.query(Attempt)
        .filter(Attempt.user_id == user.id, Attempt.exam_id == exam.id, Attempt.status == "in_progress")
        .one_or_none()
    )
    if active is not None:
        return active
    attempt = Attempt(
        user_id=user.id,
        exam_id=exam.id,
        status="in_progress",
        duration_minutes_snapshot=exam.duration_minutes,
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return attempt


def get_attempt(db: Session, attempt_id: int) -> Attempt:
    attempt = db.get(Attempt, attempt_id)
    if attempt is None:
        raise AttemptNotFoundError("Attempt not found.")
    return attempt


def get_attempt_for_user(db: Session, user: User, attempt_id: int) -> Attempt:
    attempt = get_attempt(db, attempt_id)
    if attempt.user_id != user.id and user.role != "admin":
        raise NoAccessToAttemptError("You do not have access to this attempt.")
    return attempt


def remaining_seconds(attempt: Attempt) -> int:
    if attempt.submitted_at is not None:
        return 0
    expires = attempt.expires_at
    now = utcnow()
    return max(0, int((expires - now).total_seconds()))


def ensure_answerable(attempt: Attempt) -> None:
    if attempt.status != "in_progress":
        raise AttemptNotActiveError("This attempt is no longer active.")
    if attempt.is_expired:
        raise AttemptExpiredError("The attempt has expired. The exam has been auto-submitted.")


def save_answer(
    db: Session,
    *,
    attempt: Attempt,
    question_id: int,
    answer_text: str,
    answer_source: str = "typed",
) -> Answer:
    """Upsert (autosave-safe) an answer for a question in this attempt."""
    ensure_answerable(attempt)
    question = db.get(Question, question_id)
    if question is None or question.exam_id != attempt.exam_id:
        raise QuestionNotInExamError("This question does not belong to the attempt's exam.")

    answer = (
        db.query(Answer)
        .filter(Answer.attempt_id == attempt.id, Answer.question_id == question_id)
        .one_or_none()
    )
    if answer is None:
        answer = Answer(
            attempt_id=attempt.id, question_id=question_id, answer_text=answer_text, answer_source=answer_source
        )
        db.add(answer)
    else:
        answer.answer_text = answer_text
        if answer_source:
            answer.answer_source = answer_source
    db.commit()
    db.refresh(answer)
    return answer


def get_answer_by_id_for_user(db: Session, user: User, answer_id: int) -> Answer:
    answer = db.get(Answer, answer_id)
    if answer is None:
        raise AttemptError("Answer not found.")
    attempt = db.get(Attempt, answer.attempt_id)
    if attempt is not None and attempt.user_id != user.id and user.role != "admin":
        raise NoAccessToAttemptError("You do not have access to this answer.")
    return answer


def list_answers_for_attempt(db: Session, attempt: Attempt) -> list[Answer]:
    return (
        db.query(Answer).filter(Answer.attempt_id == attempt.id).order_by(Answer.question_id).all()
    )


def build_attempt_response(attempt: Attempt) -> dict:
    return {
        "id": attempt.id,
        "exam_id": attempt.exam_id,
        "user_id": attempt.user_id,
        "started_at": attempt.started_at,
        "submitted_at": attempt.submitted_at,
        "status": attempt.status,
        "total_score": attempt.total_score,
        "expires_at": attempt.expires_at,
        "is_expired": attempt.is_expired,
        "remaining_seconds": remaining_seconds(attempt),
    }