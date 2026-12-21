"""Evaluation orchestration: turns raw inputs into a stored evaluation.

Keeps the API routes thin: routes call ``evaluation_service`` and get back a
complete evaluation that can optionally be persisted against an Answer row.
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.ai.answer_evaluator import BaseEvaluator, EvaluationResult, SemanticEvaluator
from app.ai.model_manager import ModelLoadError
from app.db.models import Answer, Evaluation, Result
from app.services.feedback_service import FeedbackBundle, FeedbackService, feedback_service

logger = logging.getLogger(__name__)


class EvaluationFailedError(RuntimeError):
    """Raised when evaluation cannot be completed (model load failure etc.)."""


class EvaluationService:
    def __init__(self, evaluator: BaseEvaluator | None = None, fb: FeedbackService | None = None) -> None:
        self.evaluator = evaluator or SemanticEvaluator()
        self.feedback = fb or feedback_service

    def evaluate(
        self,
        *,
        question_text: str,
        reference_answer: str,
        candidate_answer: str,
        max_marks: float,
    ) -> tuple[EvaluationResult, str, FeedbackBundle]:
        """Evaluate and return (result, feedback_text, feedback_bundle)."""
        try:
            result = self.evaluator.evaluate(
                question_text=question_text,
                reference_answer=reference_answer,
                candidate_answer=candidate_answer,
                max_marks=max_marks,
            )
        except ModelLoadError as exc:
            logger.error("Model load failure during evaluation: %s", exc)
            raise EvaluationFailedError(
                "Automated evaluation is temporarily unavailable. "
                "The answer has been saved for examiner review."
            ) from exc
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Unexpected evaluation error: %s", exc)
            raise EvaluationFailedError(
                "Automated evaluation is temporarily unavailable. "
                "The answer has been saved for examiner review."
            ) from exc

        bundle = self.feedback.generate(
            reference_answer=reference_answer,
            candidate_answer=candidate_answer,
            result=result,
        )
        return result, bundle.feedback_text, bundle

    def evaluate_and_save(
        self, db: Session, answer: Answer, question_text: str, reference_answer: str
    ) -> Evaluation:
        """Evaluate an answer row and persist/refresh its Evaluation row."""
        result, feedback_text, bundle = self.evaluate(
            question_text=question_text,
            reference_answer=reference_answer,
            candidate_answer=answer.answer_text or "",
            max_marks=answer.question.marks if answer.question else 0.0,
        )
        evaluation = (
            db.query(Evaluation).filter(Evaluation.answer_id == answer.id).one_or_none()
        )
        if evaluation is None:
            evaluation = Evaluation(answer_id=answer.id)
            db.add(evaluation)
        evaluation.semantic_score = result.semantic_score
        evaluation.concept_score = result.concept_score
        evaluation.relevance_score = result.relevance_score
        evaluation.final_score = result.final_score
        evaluation.marks_awarded = result.marks_awarded
        evaluation.max_marks = result.max_marks
        evaluation.feedback = feedback_text
        evaluation.evaluation_metadata = {
            "backend": result.backend,
            "concepts": result.concepts,
            "covered_concepts": result.covered_concepts,
            "strengths": bundle.strengths,
            "improvements": bundle.improvements,
            "grade_band": bundle.grade_band,
            "contradiction_detected": result.contradiction_detected,
            "contradiction_penalty": result.contradiction_penalty,
            "calibration_curve": result.calibration_curve,
            "weights": {
                "semantic": self.evaluator.semantic_weight,
                "concept": self.evaluator.concept_weight,
                "relevance": self.evaluator.relevance_weight,
            },
        }
        db.flush()
        return evaluation

    def backend_name(self) -> str:
        return getattr(self.evaluator, "name", "semantic")

    def override_evaluation(
        self,
        db: Session,
        evaluation: Evaluation,
        marks_awarded: float,
        note: str = "",
    ) -> Evaluation:
        """Examiner override of an AI-generated score (explainable review).

        Recomputes the parent attempt's total and the stored Result row so the
        override is reflected everywhere.
        """
        max_marks = evaluation.max_marks or 0.0
        if marks_awarded > max_marks:
            raise ValueError(f"marks_awarded ({marks_awarded}) cannot exceed max_marks ({max_marks}).")
        evaluation.marks_awarded = round(max(0.0, marks_awarded), 2)
        evaluation.final_score = round(evaluation.marks_awarded / max_marks, 4) if max_marks else 0.0
        evaluation.overridden = True
        meta = dict(evaluation.evaluation_metadata or {})
        meta["override"] = {"note": note, "overridden": True}
        evaluation.evaluation_metadata = meta

        attempt = evaluation.answer.attempt
        total = sum(
            (ev.marks_awarded or 0.0)
            for ev in db.query(Evaluation).join(Answer).filter(Answer.attempt_id == attempt.id)
        )
        attempt.total_score = round(total, 2)
        # Core UPDATE: SQLAlchemy's JSON equality detection would treat an
        # equal-valued summary as unchanged; an explicit update always persists.
        result = db.query(Result).filter(Result.attempt_id == attempt.id).one_or_none()
        if result is not None:
            summary = dict(result.evaluation_summary or {})
            if summary.get("question_scores"):
                for q in summary["question_scores"]:
                    if q["question_id"] == evaluation.answer.question_id:
                        q["marks_awarded"] = evaluation.marks_awarded
                        q["status"] = "overridden"
            db.query(Result).filter(Result.attempt_id == attempt.id).update(
                {
                    "marks_obtained": round(total, 2),
                    "percentage": (
                        round((total / result.total_marks) * 100.0, 2)
                        if result.total_marks
                        else None
                    ),
                    "evaluation_summary": summary,
                },
                synchronize_session=False,
            )
        db.commit()
        logger.info(
            "Examiner overrode evaluation %s -> %.2f (was AI %.2f)",
            evaluation.id,
            evaluation.marks_awarded,
            evaluation.final_score,
        )
        return evaluation


evaluation_service = EvaluationService()