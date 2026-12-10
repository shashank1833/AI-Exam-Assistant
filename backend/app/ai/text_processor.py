"""Lightweight text-processing utilities used by the evaluation pipeline."""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

try:
    from nltk.corpus import stopwords as _nltk_stopwords
    try:
        _STOPWORDS: set[str] = set(_nltk_stopwords.words("english"))
    except LookupError:
        _STOPWORDS = set()
except Exception:  # pragma: no cover - fallback
    _STOPWORDS = set()

# Inline fallback set so the app works fully offline without NLTK data.
_FALLBACK_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "else", "when", "while",
    "of", "at", "by", "for", "with", "about", "against", "between", "into",
    "through", "during", "before", "after", "above", "below", "to", "from",
    "up", "down", "in", "out", "on", "off", "over", "under", "again", "further",
    "once", "here", "there", "all", "any", "both", "each", "few", "more",
    "most", "other", "some", "such", "no", "nor", "not", "only", "own",
    "same", "so", "than", "too", "very", "s", "t", "can", "will", "just",
    "don", "should", "now", "i", "me", "my", "myself", "we", "our", "ours",
    "you", "your", "yours", "he", "him", "his", "she", "her", "hers", "it",
    "its", "they", "them", "their", "what", "which", "who", "whom", "this",
    "that", "these", "those", "am", "is", "are", "was", "were", "be", "been",
    "being", "have", "has", "had", "having", "do", "does", "did", "doing",
    "would", "could", "should", "may", "might", "must", "shall", "one", "two",
    "also", "however", "therefore", "because", "thus", "hence", "henceforth",
    "as", "its", "via", "etc", "eg", "ie",
}
_USE_STOPWORDS = _STOPWORDS if _STOPWORDS else _FALLBACK_STOPWORDS

_WORD_RE = re.compile(r"[a-zA-Z][a-zA-Z'-]{2,}")

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def normalize_text(text: str) -> str:
    """Lowercase, collapse whitespace, strip punctuation runs."""
    if not text:
        return ""
    cleaned = re.sub(r"[^\w\s'-]", " ", text.lower())
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def tokenize(text: str) -> list[str]:
    return _WORD_RE.findall(normalize_text(text))


def remove_stopwords(tokens: list[str]) -> list[str]:
    return [t for t in tokens if t not in _USE_STOPWORDS]


def split_sentences(text: str) -> list[str]:
    if not text:
        return []
    # deterministic regex-based splitter (avoids NLTK punkt data download)
    parts = _SENTENCE_SPLIT_RE.split(text.strip())
    return [re.sub(r"\s+", " ", p).strip() for p in parts if p.strip()]


def content_words(text: str) -> list[str]:
    return remove_stopwords(tokenize(text))


def _weighted_keywords(sentence: str) -> list[str]:
    norm = normalize_text(sentence)
    tokens = content_words(norm)
    counts: dict[str, int] = {}
    for tok in tokens:
        counts[tok] = counts.get(tok, 0) + 1
    scored = sorted(
        counts.items(),
        key=lambda kv: (kv[1] * min(len(kv[0]), 12), -norm.index(kv[0])),
        reverse=True,
    )
    return [kw for kw, _ in scored[:8]]


_NEGATION_TERMS = {
    "not", "never", "no", "cannot", "can't", "cant", "doesn't", "doesnt",
    "don't", "dont", "won't", "wont", "without", "fails", "failed", "neither", "nor", "opposite", "false"
}


def detect_negations(text: str) -> list[str]:
    """Detect negated contexts in text (e.g., 'not hide data', 'cannot inherit')."""
    words = tokenize(text)
    negations = []
    for i, w in enumerate(words):
        if w in _NEGATION_TERMS:
            # capture window of 3 words following negation
            window = words[i + 1: i + 4]
            if window:
                negations.append(" ".join(window))
    return negations


def detect_contradiction(reference: str, candidate: str) -> float:
    """Compute contradiction penalty between 0.0 and 1.0.

    Detects if the candidate overtly asserts a negative polarity on core reference concepts.
    """
    ref_norm = normalize_text(reference)
    cand_negations = detect_negations(candidate)
    if not cand_negations:
        return 0.0

    ref_words = set(content_words(ref_norm))
    matches = 0
    for neg_phrase in cand_negations:
        neg_words = set(content_words(neg_phrase))
        if len(neg_words & ref_words) >= 1:
            matches += 1

    if matches > 0:
        return min(1.0, 0.35 + 0.25 * matches)
    return 0.0


def extract_concepts(reference: str, max_concepts: int = 12) -> list[str]:
    """Extract multi-word concept phrases, clean n-grams, and key concepts from a reference answer."""
    sentences = split_sentences(reference)
    concepts: list[str] = []
    seen: set[str] = set()

    for sentence in sentences:
        clean_words = content_words(sentence)
        if len(clean_words) >= 3:
            phrase = remove_stopwords(tokenize(sentence))
            concept = " ".join(phrase)
            if concept not in seen and len(phrase) >= 2:
                seen.add(concept)
                concepts.append(concept)

        # Extract 2-grams and 3-grams of clean content words
        for n in (2, 3):
            for i in range(len(clean_words) - n + 1):
                chunk = " ".join(clean_words[i:i + n])
                if chunk not in seen and len(chunk) >= 5:
                    seen.add(chunk)
                    concepts.append(chunk)

    # ensure single-word concepts appear too
    for sentence in sentences[:6]:
        for kw in _weighted_keywords(sentence):
            if len(concepts) >= max_concepts * 2:
                break
            if kw not in seen and len(kw) >= 4:
                seen.add(kw)
                concepts.append(kw)

    # Prioritize balanced mix: phrases first, then keywords
    phrases = [c for c in concepts if len(c.split()) > 1]
    keywords = [c for c in concepts if len(c.split()) == 1]
    result = phrases[: max_concepts // 2] + keywords[: max_concepts // 2]
    # fill remaining slots if any
    for c in concepts:
        if c not in result:
            result.append(c)
        if len(result) >= max_concepts:
            break
    return result[:max_concepts]