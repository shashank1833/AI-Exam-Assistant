"""Result service: submission-time scoring pipeline and result aggregation."""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Answer, Attempt, Exam, MonitoringEvent, Result, User
from app.db.models import utcnow as db_utcnow
from app.services.evaluation_service import (
    EvaluationFailedError,
    evaluation_service,
)

logger = logging.getLogger(__name__)


class ResultService:
    """Orchestrates attempt submission: evaluates every answer, aggregates
    scores and monitoring data, and stores/marks a Result row."""

    def submit_attempt(self, db: Session, attempt: Attempt, *, force_expired: bool = False) -> Result:
        if attempt.status == "submitted" and attempt.result is not None:
            return attempt.result

        if not force_expired and attempt.is_expired:
            # treat expired in-progress attempts as auto-submitted
            attempt.status = "expired"

        questions = attempt.exam.questions
        question_scores = []
        strengths: list[str] = []
        improvements: list[str] = []
        evaluation_status = "completed"
        total_marks = 0.0
        marks_obtained = 0.0

        for question in questions:
            max_marks = question.marks or 0.0
            total_marks += max_marks
            answer = (
                db.query(Answer)
                .filter(Answer.attempt_id == attempt.id, Answer.question_id == question.id)
                .one_or_none()
            )
            if answer is None or not (answer.answer_text or "").strip():
                # no answer -> known outcome, not an infrastructure failure
                question_scores.append(
                    {
                        "question_id": question.id,
                        "question_text": question.question_text,
                        "marks_awarded": 0.0,
                        "max_marks": max_marks,
                        "semantic_score": 0.0,
                        "concept_score": 0.0,
                        "relevance_score": 0.0,
                        "feedback": "No answer was submitted for this question.",
                        "status": "unanswered",
                    }
                )
                improvements.append("One or more questions were left unanswered.")
                continue

            try:
                evaluation = evaluation_service.evaluate_and_save(
                    db, answer, question.question_text, question.reference_answer or ""
                )
                awarded = evaluation.marks_awarded or 0.0
                marks_obtained += awarded
                metadata = evaluation.evaluation_metadata or {}
                for s in metadata.get("strengths") or []:
                    if s not in strengths:
                        strengths.append(s)
                for i in metadata.get("improvements") or []:
                    if i not in improvements:
                        improvements.append(i)
                question_scores.append(
                    {
                        "question_id": question.id,
                        "question_text": question.question_text,
                        "marks_awarded": round(awarded, 2),
                        "max_marks": max_marks,
                        "semantic_score": evaluation.semantic_score,
                        "concept_score": evaluation.concept_score,
                        "relevance_score": evaluation.relevance_score,
                        "feedback": evaluation.feedback,
                        "status": "evaluated",
                    }
                )
                # aggregate feedback parts when available
            except EvaluationFailedError as exc:
                logger.warning("Evaluation failed for attempt %s question %s: %s", attempt.id, question.id, exc)
                evaluation_status = "in_review"
                question_scores.append(
                    {
                        "question_id": question.id,
                        "question_text": question.question_text,
                        "marks_awarded": None,
                        "max_marks": max_marks,
                        "semantic_score": None,
                        "concept_score": None,
                        "relevance_score": None,
                        "feedback": str(exc),
                        "status": "pending_review",
                    }
                )

        # Only server-verified monitoring events count toward automatic flagging;
        # candidate-reported client events remain visible for examiner review.
        verified_events = [
            e
            for e in attempt.monitoring_events
            if (e.event_metadata or {}).get("source") != "client"
            and (e.event_metadata or {}).get("verified", True) is not False
        ]
        suspicious_count = len(verified_events)
        threshold = get_settings().SUSPICIOUS_EVENT_THRESHOLD
        final_status = "flagged" if suspicious_count >= threshold else "completed"
        if evaluation_status == "in_review":
            final_status = "in_review"

        percentage = round((marks_obtained / total_marks) * 100.0, 2) if total_marks else None

        result = db.query(Result).filter(Result.attempt_id == attempt.id).one_or_none()
        if result is None:
            # assign through the relationship so both sides stay in sync
            result = Result()
            attempt.result = result
            db.add(result)
            db.flush()

        result.total_marks = round(total_marks, 2)
        result.marks_obtained = round(marks_obtained, 2)
        result.percentage = percentage
        result.evaluation_summary = {
            "question_scores": question_scores,
            "evaluation_status": evaluation_status,
            "strengths": strengths[:6],
            "improvements": improvements[:8],
        }
        result.suspicious_event_count = suspicious_count
        result.final_status = final_status

        attempt.status = "submitted" if not force_expired else "expired"
        attempt.submitted_at = db_utcnow()
        attempt.total_score = round(marks_obtained, 2)

        db.flush()
        db.commit()
        logger.info(
            "Attempt %s submitted by user %s -> %.2f/%.2f (status=%s, events=%s)",
            attempt.id,
            attempt.user_id,
            result.marks_obtained,
            result.total_marks,
            final_status,
            suspicious_count,
        )
        return result

    def get_result_for_attempt(self, db: Session, attempt_id: int) -> Result | None:
        return db.query(Result).filter(Result.attempt_id == attempt_id).one_or_none()

    def compose_result_response(self, db: Session, attempt: Attempt) -> dict:
        result = attempt.result or self.get_result_for_attempt(db, attempt.id)
        summary = (result.evaluation_summary or {}) if result else {}
        question_scores = summary.get("question_scores", [])
        return {
            "attempt_id": attempt.id,
            "exam_id": attempt.exam_id,
            "exam_title": attempt.exam.title if attempt.exam else "",
            "total_marks": (result.total_marks if result else 0.0),
            "marks_obtained": (result.marks_obtained if result else 0.0),
            "percentage": (result.percentage if result else None),
            "final_status": (result.final_status if result else "submitted"),
            "suspicious_event_count": (result.suspicious_event_count if result else 0),
            "evaluation_status": summary.get("evaluation_status", "completed"),
            "question_scores": question_scores,
            "strengths": summary.get("strengths", []),
            "improvements": summary.get("improvements", []),
            "created_at": (result.created_at if result else None),
        }

    def admin_overview(self, db: Session) -> list[dict]:
        rows = (
            db.query(Attempt)
            .join(Result)
            .join(Attempt.exam)
            .join(Attempt.candidate)
            .order_by(Attempt.started_at.desc())
            .all()
        )
        overview = []
        for attempt in rows:
            result = attempt.result
            submitted = attempt.submitted_at or attempt.started_at
            duration = int((submitted - attempt.started_at).total_seconds())
            overview.append(
                {
                    "attempt_id": attempt.id,
                    "candidate_id": attempt.candidate.id,
                    "candidate_name": attempt.candidate.name,
                    "candidate_email": attempt.candidate.email,
                    "exam_id": attempt.exam_id,
                    "exam_title": attempt.exam.title if attempt.exam else "",
                    "marks_obtained": (result.marks_obtained if result else None),
                    "total_marks": (result.total_marks if result else 0.0),
                    "percentage": (result.percentage if result else None),
                    "final_status": (result.final_status if result else attempt.status),
                    "suspicious_event_count": (result.suspicious_event_count if result else 0),
                    "started_at": attempt.started_at,
                    "submitted_at": attempt.submitted_at,
                    "duration_seconds": duration,
                }
            )
        return overview

    def stats(self, db: Session) -> dict:
        from sqlalchemy import func

        total_exams = db.query(func.count(Exam.id)).scalar() or 0
        total_candidates = db.query(User).filter(User.role == "candidate").count()
        completed = db.query(Attempt).filter(Attempt.status == "submitted").count()
        avg_score = db.query(func.avg(Attempt.total_score)).filter(Attempt.total_score.isnot(None)).scalar()
        suspicious_event_count = db.query(MonitoringEvent).count()
        flagged = db.query(Result).filter(Result.final_status == "flagged").count()
        return {
            "total_exams": total_exams,
            "total_candidates": total_candidates,
            "completed_attempts": completed,
            "average_score": round(float(avg_score), 2) if avg_score is not None else None,
            "suspicious_events": suspicious_event_count,
            "flagged_attempts": flagged,
        }


result_service = ResultService()