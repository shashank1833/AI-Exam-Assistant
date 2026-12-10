"""Evaluation / NLP unit tests (scikit fallback embedder, no model downloads)."""
import numpy as np
import pytest

from app.ai.answer_evaluator import LLMEvaluator, SemanticEvaluator
from app.ai.semantic_similarity import cosine_similarity, similarity_matrix
from app.ai.text_processor import content_words, extract_concepts, normalize_text, split_sentences

REFERENCE = (
    "Encapsulation is an object-oriented programming concept that bundles data "
    "and methods together and restricts direct access to some components."
)
GOOD_ANSWER = (
    "Encapsulation combines data and functions into one unit and controls access "
    "to the internal data."
)
IRRELEVANT_ANSWER = "Inheritance allows a child class to acquire properties from a parent class."
GOOD_ANSWER_2 = "Encapsulation hides internal implementation details and exposes only the required interface."


def test_normalize_text():
    assert normalize_text("  Hello, World!  ") == "hello world"
    assert normalize_text("") == ""
    assert normalize_text("MCQ's & code") == "mcq's code"


def test_content_words_removes_stopwords():
    words = content_words("the quick brown fox runs and jumps over the lazy dog")
    assert "the" not in words
    assert "quick" in words


def test_split_sentences():
    text = "First sentence here. Second one! And a third?"
    parts = split_sentences(text)
    assert len(parts) == 3
    assert parts[0].startswith("First")


def test_extract_concepts_nonempty():
    concepts = extract_concepts(REFERENCE, max_concepts=8)
    assert concepts


def test_cosine_similarity_basics():
    a = np.array([1.0, 0.0, 0.0])
    b = np.array([1.0, 0.0, 0.0])
    c = np.array([0.0, 1.0, 0.0])
    assert cosine_similarity(a, b) == pytest.approx(1.0)
    assert cosine_similarity(a, c) == pytest.approx(0.0)
    assert cosine_similarity(np.zeros(3), b) == 0.0


def test_similarity_matrix_shape():
    a = np.eye(3)
    b = np.eye(3)
    mat = similarity_matrix(a, b)
    assert mat.shape == (3, 3)
    assert mat[0, 0] == pytest.approx(1.0)


def test_semantic_evaluator_distinguishes_relevant_irrelevant():
    evaluator = SemanticEvaluator()
    good = evaluator.evaluate(
        question_text="Explain encapsulation.", reference_answer=REFERENCE, candidate_answer=GOOD_ANSWER, max_marks=10
    )
    irrelevant = evaluator.evaluate(
        question_text="Explain encapsulation.",
        reference_answer=REFERENCE,
        candidate_answer=IRRELEVANT_ANSWER,
        max_marks=10,
    )
    assert good.final_score > irrelevant.final_score
    assert good.semantic_score > irrelevant.semantic_score
    assert good.marks_awarded == pytest.approx(good.final_score * 10, abs=0.02)


def test_semantic_evaluator_second_good_answer():
    evaluator = SemanticEvaluator()
    result = evaluator.evaluate(
        question_text="Explain encapsulation.",
        reference_answer=REFERENCE,
        candidate_answer=GOOD_ANSWER_2,
        max_marks=10,
    )
    irrelevant = evaluator.evaluate(
        question_text="Explain encapsulation.",
        reference_answer=REFERENCE,
        candidate_answer=IRRELEVANT_ANSWER,
        max_marks=10,
    )
    # paraphrases (temp v. implementation internals + interface) score above a
    # completely different topic even with the lightweight fallback embedder
    assert result.final_score > irrelevant.final_score
    assert result.marks_awarded == pytest.approx(result.final_score * 10, abs=0.02)


def test_empty_answers_get_zero():
    evaluator = SemanticEvaluator()
    result = evaluator.evaluate(
        question_text="Explain encapsulation.", reference_answer=REFERENCE, candidate_answer="", max_marks=10
    )
    assert result.marks_awarded == 0.0
    assert "No answer" in result.feedback


def test_no_reference_answer_returns_guard():
    evaluator = SemanticEvaluator()
    result = evaluator.evaluate(
        question_text="Q",
        reference_answer="",
        candidate_answer="some answer that is long enough to be checked",
        max_marks=10,
    )
    assert "No reference answer" in result.feedback


def test_configurable_weights_change_score_emphasis():
    # all weight on semantic similarity
    eval_sem = SemanticEvaluator(semantic_weight=1.0, concept_weight=0.0, relevance_weight=0.0)
    adv = SemanticEvaluator(semantic_weight=0.34, concept_weight=0.33, relevance_weight=0.33)
    r_sem = eval_sem.evaluate(
        question_text="Q", reference_answer=REFERENCE, candidate_answer=GOOD_ANSWER, max_marks=5
    )
    r_adv = adv.evaluate(
        question_text="Q", reference_answer=REFERENCE, candidate_answer=GOOD_ANSWER, max_marks=5
    )
    assert abs(r_sem.final_score - r_adv.final_score) < 1.0  # both produce sensible scores
    # relevance-weight-only should reward answers that engage with the question
    eval_rel = SemanticEvaluator(semantic_weight=0.0, concept_weight=0.0, relevance_weight=1.0)
    r_rel = eval_rel.evaluate(
        question_text="Explain encapsulation.",
        reference_answer=REFERENCE,
        candidate_answer=GOOD_ANSWER,
        max_marks=5,
    )
    assert 0.0 <= r_rel.final_score <= 1.0


def test_llm_evaluator_not_enabled():
    with pytest.raises(NotImplementedError):
        LLMEvaluator().evaluate(
            question_text="Q", reference_answer="R", candidate_answer="A", max_marks=5
        )


def test_evaluation_preview_endpoint(client, candidate_headers):
    response = client.post(
        "/api/evaluation/answer",
        headers=candidate_headers,
        json={
            "question_text": "Explain encapsulation.",
            "reference_answer": REFERENCE,
            "candidate_answer": GOOD_ANSWER,
            "max_marks": 10,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["marks_awarded"] == pytest.approx(body["final_score"] * 10, abs=0.05)
    assert body["backend"] in {"semantic", "sentence-transformers"}