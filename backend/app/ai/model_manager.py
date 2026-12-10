"""Model manager: lazy-load and cache ML models.

Only loads heavyweight models on first use so the application starts fast
and does not reload them per request. The sentence-transformers backend is
used when available; otherwise a self-contained scikit/numpy bag-of-words
fallback keeps the whole application functional offline.
"""
from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod
from typing import Sequence

import numpy as np

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class ModelLoadError(RuntimeError):
    """Raised when an embedding model cannot be loaded."""


class EmbeddingProvider(ABC):
    name: str = "base"

    @abstractmethod
    def embed(self, texts: Sequence[str]) -> np.ndarray:
        """Return an (n, d) float matrix of embeddings."""

    @abstractmethod
    def available(self) -> bool:
        """Return True when this provider can run on the current machine."""


class SentenceTransformerProvider(EmbeddingProvider):
    name = "sentence-transformers"

    def __init__(self, model_name: str) -> None:
        self._model_name = model_name
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:  # pragma: no cover
                raise ModelLoadError(
                    "sentence-transformers is not installed. Install PyTorch and "
                    "sentence-transformers, or set EMBEDDING_BACKEND=scikit."
                ) from exc
            logger.info("Loading sentence transformer model: %s", self._model_name)
            model = SentenceTransformer(self._model_name)
            self._model = model
            logger.info("Sentence transformer loaded and cached.")
        return self._model

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        model = self._load()
        cleaned = [t if isinstance(t, str) and t.strip() else " " for t in texts]
        vectors = model.encode(cleaned, convert_to_numpy=True, normalize_embeddings=False)
        return np.asarray(vectors, dtype=float)

    def available(self) -> bool:
        try:
            import sentence_transformers  # noqa: F401

            return True
        except ImportError:
            return False


class TfidfFallbackProvider(EmbeddingProvider):
    """Offline fallback embedder (bag-of-words with global idf weights).

    Not a neural model; it provides keyword-weighted vectors so the system
    remains fully functional when PyTorch/sentence-transformers are absent.
    Documented limitation: no synonym generalization.
    """

    name = "scikit-bow"

    def __init__(self) -> None:
        self._vocab: dict[str, int] = {}
        self._doc_freq: dict[str, int] = {}
        self._total_docs = 0

    @staticmethod
    def _tokens(text: str) -> list[str]:
        import re

        tokens = re.findall(r"[a-zA-Z][a-zA-Z'-]{2,}", text.lower())
        # crude stop-word filter keeps terms informative
        stop = {
            "the", "and", "or", "for", "with", "a", "an", "is", "are", "was",
            "were", "be", "of", "to", "in", "on", "that", "this", "it", "as",
            "by", "at", "from", "but", "not", "can", "could", "would", "will",
            "should", "also", "when", "what", "which", "who", "these", "those",
        }
        return [t for t in tokens if t not in stop and len(t) >= 3]

    def _register(self, tokens: list[str]) -> None:
        for t in set(tokens):
            if t not in self._vocab:
                self._vocab[t] = len(self._vocab)
        self._total_docs += 1
        for t in set(tokens):
            self._doc_freq[t] = self._doc_freq.get(t, 0) + 1

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        matrix = []
        for text in texts:
            tokens = self._tokens(text)
            self._register(tokens)
        n = self._total_docs
        for text in texts:
            tokens = self._tokens(text)
            counts: dict[int, int] = {}
            for t in tokens:
                idx = self._vocab[t]
                counts[idx] = counts.get(idx, 0) + 1
            vec = np.zeros(len(self._vocab), dtype=float)
            for idx, cnt in counts.items():
                df = max(self._doc_freq.get(t, 1) for t, i in self._vocab.items() if i == idx)
                tf = 1.0 + np.log(cnt)
                idf = np.log((1.0 + n) / (1.0 + df)) + 1.0
                vec[idx] = tf * idf
            norm = float(np.linalg.norm(vec))
            if norm:
                vec /= norm
            matrix.append(vec)
        return np.asarray(matrix, dtype=float)

    def available(self) -> bool:
        return True


class ModelManager:
    """Thread-safe cache of heavy models."""

    def __init__(self) -> None:
        self._embedder: EmbeddingProvider | None = None
        self._lock = threading.Lock()
        self._backend_used: str | None = None

    def get_embedder(self) -> EmbeddingProvider:
        if self._embedder is not None:
            return self._embedder
        with self._lock:
            if self._embedder is not None:
                return self._embedder
            settings = get_settings()
            requested = settings.EMBEDDING_BACKEND
            if requested == "sentence-transformers":
                provider = SentenceTransformerProvider(settings.EMBEDDING_MODEL)
                if not provider.available():
                    raise ModelLoadError(
                        "EMBEDDING_BACKEND=sentence-transformers but the package is not installed."
                    )
                self._embedder = provider
            elif requested == "scikit" or requested == "bow":
                self._embedder = TfidfFallbackProvider()
            else:  # auto
                st = SentenceTransformerProvider(settings.EMBEDDING_MODEL)
                if st.available():
                    self._embedder = st
                else:
                    logger.warning(
                        "sentence-transformers not available; using the scikit fallback embedder."
                    )
                    self._embedder = TfidfFallbackProvider()
            self._backend_used = self._embedder.name
            logger.info("Embedding backend: %s", self._backend_used)
        return self._embedder

    def reset(self) -> None:
        with self._lock:
            self._embedder = None
            self._backend_used = None

    @property
    def backend(self) -> str | None:
        return self._backend_used


model_manager = ModelManager()