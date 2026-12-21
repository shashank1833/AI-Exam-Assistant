"""Exam and question management business logic (admin-gated)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.models import Attempt, Exam, Question, User


class ExamError(Exception):
    pass


class ExamNotFoundError(ExamError):
    pass


class QuestionNotFoundError(ExamError):
    pass


class ExamLockedError(ExamError):
    pass


def _ensure_no_active_attempts(db: Session, exam_id: int) -> None:
    active = (
        db.query(Attempt)
        .filter(Attempt.exam_id == exam_id, Attempt.status == "in_progress")
        .first()
    )
    if active is not None:
        raise ExamLockedError(
            "Cannot modify or delete an exam while candidates have in-progress attempts."
        )


def list_exams(db: Session) -> list[Exam]:
    return db.query(Exam).order_by(Exam.created_at.desc()).all()


def get_exam(db: Session, exam_id: int) -> Exam:
    exam = db.get(Exam, exam_id)
    if exam is None:
        raise ExamNotFoundError("Exam not found.")
    return exam


def create_exam(db: Session, *, admin: User, title, description, duration_minutes, total_marks) -> Exam:
    exam = Exam(
        title=title,
        description=description or "",
        duration_minutes=duration_minutes,
        total_marks=total_marks,
        created_by=admin.id,
    )
    db.add(exam)
    db.commit()
    db.refresh(exam)
    return exam


def update_exam(db: Session, exam: Exam, *, data: dict) -> Exam:
    _ensure_no_active_attempts(db, exam.id)
    for key, value in data.items():
        if value is not None:
            setattr(exam, key, value)
    db.commit()
    db.refresh(exam)
    return exam


def delete_exam(db: Session, exam: Exam) -> None:
    _ensure_no_active_attempts(db, exam.id)
    db.delete(exam)
    db.commit()


def list_questions(db: Session, exam_id: int) -> list[Question]:
    exam = get_exam(db, exam_id)
    return sorted(exam.questions, key=lambda q: q.id)


def create_question(
    db: Session, *, exam: Exam, question_text, reference_answer, marks, question_type
) -> Question:
    _ensure_no_active_attempts(db, exam.id)
    question = Question(
        question_text=question_text,
        reference_answer=reference_answer or "",
        marks=marks,
        question_type=question_type,
    )
    # appending through the relationship keeps the exam's collection in sync
    exam.questions.append(question)
    db.add(question)
    _recompute_exam_total(db, exam)
    db.commit()
    db.refresh(question)
    db.refresh(exam)
    return question


def get_question(db: Session, question_id: int) -> Question:
    question = db.get(Question, question_id)
    if question is None:
        raise QuestionNotFoundError("Question not found.")
    return question


def update_question(db: Session, question: Question, *, data: dict) -> Question:
    _ensure_no_active_attempts(db, question.exam_id)
    for key, value in data.items():
        if value is not None:
            setattr(question, key, value)
    db.commit()
    _recompute_exam_total(db, question.exam)
    db.refresh(question)
    return question


def delete_question(db: Session, question: Question) -> None:
    _ensure_no_active_attempts(db, question.exam_id)
    exam = question.exam
    db.delete(question)
    db.commit()
    _recompute_exam_total(db, exam)


def _recompute_exam_total(db: Session, exam: Exam) -> None:
    exam.total_marks = round(sum(q.marks or 0.0 for q in exam.questions), 2)
    db.commit()