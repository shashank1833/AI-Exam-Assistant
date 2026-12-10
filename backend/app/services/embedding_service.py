"""Embedding service facade in front of the model manager."""
from __future__ import annotations

import numpy as np

from app.ai.model_manager import ModelManager, model_manager


class EmbeddingService:
    def __init__(self, manager: ModelManager) -> None:
        self._manager = manager

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 0), dtype=float)
        return self._manager.get_embedder().embed(texts)

    @property
    def backend(self) -> str | None:
        try:
            return self._manager.get_embedder().name
        except Exception:
            return None


embedding_service = EmbeddingService(model_manager)