"""Answer-evaluation pipeline.

Uses semantic embeddings (not keyword matching). Scores combine:

    semantic similarity  (60% by default)
    concept coverage     (25%)
    answer relevance     (15%)

Weights are read from configuration at construction time.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import numpy as np

from app.ai import text_processor as tp
from app.ai.model_manager import ModelLoadError
from app.ai.semantic_similarity import cosine_similarity, similarity_matrix
from app.core.config import get_settings
from app.services.embedding_service import EmbeddingService, embedding_service


@dataclass
class EvaluationResult:
    semantic_score: float = 0.0
    concept_score: float = 0.0
    relevance_score: float = 0.0
    final_score: float = 0.0
    marks_awarded: float = 0.0
    max_marks: float = 0.0
    feedback: str = ""
    backend: str = "unknown"
    concepts: list[str] = field(default_factory=list)
    covered_concepts: list[str] = field(default_factory=list)
    overridden: bool = False
    contradiction_detected: bool = False
    contradiction_penalty: float = 0.0
    calibration_curve: str = "smooth"


def calibrate_score(raw: float, mode: str = "smooth") -> float:
    """Apply non-linear score calibration to map raw embedding metrics to academic grading bands."""
    clamped = max(0.0, min(1.0, raw))
    if mode == "linear":
        return clamped
    elif mode == "sigmoid":
        # Centered logistic calibration around 0.55
        k = 8.0
        x0 = 0.55
        val = 1.0 / (1.0 + np.exp(-k * (clamped - x0)))
        return float(np.clip(val, 0.0, 1.0))
    else:  # "smooth" / S-curve (standard)
        # Power smoothing giving fair partial credit without artificial inflation
        if clamped >= 0.85:
            # High-end preservation
            return float(min(1.0, 0.85 + (clamped - 0.85) * 1.0))
        elif clamped >= 0.45:
            # Mild uplift for solid partial answers
            return float(clamped ** 0.90)
        else:
            # Low-end strictness
            return float(clamped ** 1.15)


class BaseEvaluator(ABC):
    """Interface so LLM/Hybrid evaluators can be added without touching callers."""

    name: str = "base"

    @abstractmethod
    def evaluate(
        self,
        *,
        question_text: str,
        reference_answer: str,
        candidate_answer: str,
        max_marks: float,
        semantic_weight: float | None = None,
        concept_weight: float | None = None,
        relevance_weight: float | None = None,
    ) -> EvaluationResult:
        raise NotImplementedError


class SemanticEvaluator(BaseEvaluator):
    name = "semantic"

    def __init__(
        self,
        emb_service: EmbeddingService | None = None,
        semantic_weight: float | None = None,
        concept_weight: float | None = None,
        relevance_weight: float | None = None,
        concept_limit: int = 12,
    ) -> None:
        self._emb = emb_service or embedding_service
        settings = get_settings()
        self.semantic_weight = semantic_weight if semantic_weight is not None else settings.SEMANTIC_WEIGHT
        self.concept_weight = concept_weight if concept_weight is not None else settings.CONCEPT_WEIGHT
        self.relevance_weight = relevance_weight if relevance_weight is not None else settings.RELEVANCE_WEIGHT
        self.concept_limit = concept_limit

    # ------------------------------------------------------------------ public

    def evaluate(
        self,
        *,
        question_text: str,
        reference_answer: str,
        candidate_answer: str,
        max_marks: float,
        semantic_weight: float | None = None,
        concept_weight: float | None = None,
        relevance_weight: float | None = None,
    ) -> EvaluationResult:
        question_text = question_text or ""
        reference_answer = reference_answer or ""
        candidate_answer = candidate_answer or ""

        settings = get_settings()
        calib_mode = getattr(settings, "EVALUATION_CALIBRATION_CURVE", "smooth")
        result = EvaluationResult(max_marks=max_marks, backend=self.name, calibration_curve=calib_mode)

        if not candidate_answer.strip():
            result.feedback = "No answer was provided."
            return result
        if not reference_answer.strip():
            result.feedback = "No reference answer is configured for automatic evaluation."
            return result

        # Dynamic weights if provided
        sem_w = semantic_weight if semantic_weight is not None else self.semantic_weight
        con_w = concept_weight if concept_weight is not None else self.concept_weight
        rel_w = relevance_weight if relevance_weight is not None else self.relevance_weight

        semantic = self._semantic_similarity(reference_answer, candidate_answer)
        relevance = self._relevance(question_text, candidate_answer)
        concepts, covered, concept_score = self._concept_coverage(
            reference_answer, candidate_answer
        )

        raw_score = sem_w * semantic + con_w * concept_score + rel_w * relevance
        raw_score = max(0.0, min(1.0, raw_score))

        # Check for contradiction / inverted assertions
        contradiction_factor = tp.detect_contradiction(reference_answer, candidate_answer)
        negation_penalty = getattr(settings, "EVALUATION_NEGATION_PENALTY", 0.50)
        penalty_amount = 0.0

        if contradiction_factor > 0:
            penalty_amount = round(contradiction_factor * negation_penalty, 3)
            result.contradiction_detected = True
            result.contradiction_penalty = penalty_amount
            raw_score = max(0.0, raw_score * (1.0 - penalty_amount))

        final = calibrate_score(raw_score, mode=calib_mode)
        final = max(0.0, min(1.0, final))

        result.semantic_score = round(semantic, 4)
        result.concept_score = round(concept_score, 4)
        result.relevance_score = round(relevance, 4)
        result.final_score = round(final, 4)
        result.marks_awarded = round(final * max_marks, 2)
        result.concepts = concepts
        result.covered_concepts = covered
        return result

    # ------------------------------------------------------------------ internals

    def _semantic_similarity(self, reference: str, candidate: str) -> float:
        matrix = self._emb.embed([tp.normalize_text(reference), tp.normalize_text(candidate)])
        if matrix.shape[0] < 2 or matrix.shape[1] == 0:
            return 0.0
        return cosine_similarity(matrix[0], matrix[1])

    def _relevance(self, question: str, candidate: str) -> float:
        if len(candidate.strip()) < get_settings().RELEVANCE_MIN_ANSWER_CHARS:
            return 0.0
        if not question.strip():
            return 0.5
        matrix = self._emb.embed([tp.normalize_text(question), tp.normalize_text(candidate)])
        if matrix.shape[0] < 2 or matrix.shape[1] == 0:
            return 0.0
        return cosine_similarity(matrix[0], matrix[1])

    def _concept_coverage(
        self, reference: str, candidate: str
    ) -> tuple[list[str], list[str], float]:
        concepts = tp.extract_concepts(reference, max_concepts=self.concept_limit)
        if not concepts:
            return [], [], 0.0

        candidate_sentences = tp.split_sentences(candidate)
        if not candidate_sentences:
            return concepts, [], 0.0

        try:
            concept_matrix = self._emb.embed([tp.normalize_text(c) for c in concepts])
            cand_matrix = self._emb.embed([tp.normalize_text(s) for s in candidate_sentences])
        except (ModelLoadError, ValueError):  # pragma: no cover
            return concepts, [], 0.0

        if concept_matrix.shape[1] == 0 or cand_matrix.shape[1] == 0:
            return concepts, [], 0.0

        sims = similarity_matrix(concept_matrix, cand_matrix)  # (C, S)
        per_concept = sims.max(axis=1)

        covered = [
            concepts[i] for i in range(len(concepts)) if per_concept[i] >= 0.55
        ]
        concept_score = float(np.mean(per_concept)) if per_concept.size else 0.0
        return concepts, covered, round(concept_score, 4)


class LLMEvaluator(BaseEvaluator):
    """Placeholder interface for a future generative LLM evaluator.

    The application never depends on an external LLM; this class documents
    how such a backend plugs into the same pipeline.
    """

    name = "llm"

    def evaluate(
        self,
        *,
        question_text: str,
        reference_answer: str,
        candidate_answer: str,
        max_marks: float,
    ) -> EvaluationResult:
        raise NotImplementedError("LLM evaluator is not enabled in this build.")


class HybridEvaluator(BaseEvaluator):
    """Placeholder for embedding + LLM combos (documented, not implemented)."""

    name = "hybrid"

    def evaluate(
        self,
        *,
        question_text: str,
        reference_answer: str,
        candidate_answer: str,
        max_marks: float,
    ) -> EvaluationResult:
        raise NotImplementedError("Hybrid evaluator is not enabled in this build.")