"""Rule-based AI feedback generation.

Produces concise, explainable feedback (strengths / improvements / overall)
from evaluation scores and concept-coverage data. A generative LLM can later
replace this through the same service interface.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.ai.answer_evaluator import EvaluationResult


@dataclass
class FeedbackBundle:
    strengths: list[str] = field(default_factory=list)
    improvements: list[str] = field(default_factory=list)
    overall: str = ""
    feedback_text: str = ""
    grade_band: str = "Proficient"  # Excellent | Proficient | Developing | Needs Improvement


class FeedbackService:
    @staticmethod
    def _key_concepts(selected: list[str], limit: int = 4) -> list[str]:
        # keep short, readable concept phrases
        phr = [c for c in selected if len(c.split()) > 1] + [c for c in selected if len(c.split()) == 1]
        seen: list[str] = []
        for c in phr:
            if c not in seen:
                seen.append(c)
            if len(seen) >= limit:
                break
        return seen

    def generate(
        self, *, reference_answer: str, candidate_answer: str, result: EvaluationResult
    ) -> FeedbackBundle:
        strengths: list[str] = []
        improvements: list[str] = []

        if result.semantic_score >= 0.62:
            strengths.append("The answer captures the central idea of the expected response.")
        if result.semantic_score >= 0.8:
            strengths.append("The response is closely aligned with the reference answer.")
        if result.concept_score >= 0.6 and result.covered_concepts:
            for concept in self._key_concepts(result.covered_concepts):
                strengths.append(f"Correctly addressed the concept: {concept}.")

        if result.contradiction_detected:
            improvements.insert(
                0,
                f"Contradiction detected: The response negates key concepts from the reference answer (penalty: {int(result.contradiction_penalty * 100)}%).",
            )

        if result.semantic_score < 0.45:
            improvements.append("The answer is topically distant from what the question expected.")
        if result.relevance_score < 0.4:
            improvements.append("The answer does not strongly engage with the question itself.")
        if result.concept_score < 0.5 and result.concepts:
            for concept in self._key_concepts(result.concepts[:8]):
                if concept not in result.covered_concepts:
                    improvements.append(
                        f"Did not clearly address the expected concept: {concept}."
                    )

        answer_len = len((candidate_answer or "").strip())
        if 0 < answer_len < 60:
            improvements.append("The answer is brief; expanding with explanation would add clarity.")
        if not (candidate_answer or "").strip():
            improvements.insert(0, "No answer was submitted for this question.")

        if not improvements:
            improvements.append("No major gaps were detected relative to the reference answer.")

        if not strengths:
            strengths.append(
                "Answer overlaps partially with the expected response; review the reference answer."
            )

        # Determine academic grade band
        if result.final_score >= 0.85:
            grade_band = "Excellent"
        elif result.final_score >= 0.70:
            grade_band = "Proficient"
        elif result.final_score >= 0.50:
            grade_band = "Developing"
        else:
            grade_band = "Needs Improvement"

        parts = [f"[{grade_band}]"]
        if result.semantic_score >= 0.7:
            parts.append("This answer demonstrates a good understanding")
        elif result.semantic_score >= 0.45:
            parts.append("This answer demonstrates a partial understanding")
        else:
            parts.append("This answer shows limited alignment with the expected response")

        deficit = "none of the reference concepts"
        if result.concept_score < 0.5 and result.concepts:
            missing = self._key_concepts(
                [c for c in result.concepts if c not in result.covered_concepts]
            )
            deficit = ", ".join(missing[:3]) or "several expected concepts"

        parts.append(
            f"the main gaps are around {deficit}."
        )
        overall = " ".join(parts)

        feedback_text = (
            f"Grade Band: {grade_band} | "
            f"Semantic similarity: {result.semantic_score:.2f} | "
            f"Concept coverage: {result.concept_score:.2f} | "
            f"Relevance: {result.relevance_score:.2f}\n"
        )
        if strengths:
            feedback_text += "\nStrengths:\n" + "\n".join(f"- {s}" for s in strengths) + "\n"
        if improvements:
            feedback_text += "\nAreas to improve:\n" + "\n".join(f"- {i}" for i in improvements) + "\n"
        feedback_text += f"\nOverall: {overall}"

        return FeedbackBundle(
            strengths=strengths,
            improvements=improvements,
            overall=overall,
            feedback_text=feedback_text,
            grade_band=grade_band,
        )


feedback_service = FeedbackService()