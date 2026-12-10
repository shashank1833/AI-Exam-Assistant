"""Tests for enhanced AI evaluation features: calibration, negation detection, custom rubrics, and feedback bands."""
from __future__ import annotations

import pytest

from app.ai import text_processor as tp
from app.ai.answer_evaluator import SemanticEvaluator, calibrate_score
from app.services.feedback_service import feedback_service


def test_advanced_concept_extraction_with_ngrams():
    reference = "Encapsulation bundles data and methods together and exposes only a controlled public interface."
    concepts = tp.extract_concepts(reference, max_concepts=8)
    assert len(concepts) > 0
    # Should include multi-word phrases
    assert any(len(c.split()) > 1 for c in concepts)


def test_negation_detection():
    negated_text = "Encapsulation does not hide data and cannot protect integrity."
    negations = tp.detect_negations(negated_text)
    assert len(negations) >= 2
    assert any("hide" in n for n in negations)


def test_contradiction_detection_penalty():
    reference = "Encapsulation is an object-oriented concept that bundles data and methods together and hides internal state."
    good_candidate = "Encapsulation is an OOP concept that bundles data and methods together and hides internal state of objects."
    bad_contradictory_candidate = "Encapsulation does not hide data and never bundles methods."

    evaluator = SemanticEvaluator()

    good_result = evaluator.evaluate(
        question_text="Explain encapsulation in OOP.",
        reference_answer=reference,
        candidate_answer=good_candidate,
        max_marks=10.0,
    )
    assert good_result.contradiction_detected is False
    assert good_result.final_score >= 0.55

    bad_result = evaluator.evaluate(
        question_text="Explain encapsulation in OOP.",
        reference_answer=reference,
        candidate_answer=bad_contradictory_candidate,
        max_marks=10.0,
    )
    assert bad_result.contradiction_detected is True
    assert bad_result.contradiction_penalty > 0
    assert bad_result.final_score < good_result.final_score


def test_score_calibration_modes():
    # Linear calibration returns exact score
    assert calibrate_score(0.70, mode="linear") == pytest.approx(0.70)

    # Smooth calibration gives fair curve
    smooth_high = calibrate_score(0.90, mode="smooth")
    assert 0.85 <= smooth_high <= 1.0

    smooth_mid = calibrate_score(0.70, mode="smooth")
    assert smooth_mid >= 0.70  # fair partial credit

    smooth_low = calibrate_score(0.30, mode="smooth")
    assert smooth_low <= 0.30  # strict on poor quality

    # Sigmoid calibration maps to S-curve
    sig = calibrate_score(0.80, mode="sigmoid")
    assert 0.80 <= sig <= 1.0


def test_custom_rubric_weights():
    reference = "Inheritance allows code reuse."
    candidate = "Inheritance allows code reuse across classes."
    evaluator = SemanticEvaluator()

    # Emphasize concept coverage over semantic similarity
    res_concept_heavy = evaluator.evaluate(
        question_text="What is inheritance?",
        reference_answer=reference,
        candidate_answer=candidate,
        max_marks=10.0,
        semantic_weight=0.10,
        concept_weight=0.80,
        relevance_weight=0.10,
    )
    assert res_concept_heavy.marks_awarded > 0


def test_feedback_grade_bands():
    evaluator = SemanticEvaluator()
    ref = "Polymorphism is an object-oriented programming concept where an object can take many forms."
    
    # Excellent response
    exc_cand = "Polymorphism is an object-oriented programming concept where an object can take many forms and behaviors."
    exc_res = evaluator.evaluate(question_text="Explain polymorphism in OOP", reference_answer=ref, candidate_answer=exc_cand, max_marks=10.0)
    bundle_exc = feedback_service.generate(reference_answer=ref, candidate_answer=exc_cand, result=exc_res)
    assert bundle_exc.grade_band in ("Excellent", "Proficient")
    assert "Grade Band:" in bundle_exc.feedback_text

    # Empty response
    empty_res = evaluator.evaluate(question_text="Explain polymorphism in OOP", reference_answer=ref, candidate_answer="", max_marks=10.0)
    bundle_empty = feedback_service.generate(reference_answer=ref, candidate_answer="", result=empty_res)
    assert bundle_empty.grade_band == "Needs Improvement"
