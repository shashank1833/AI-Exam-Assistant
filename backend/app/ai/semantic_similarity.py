"""Cosine-similarity helpers over embedding vectors."""
from __future__ import annotations

import numpy as np


def _unit(vector: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vector))
    if not norm or np.isnan(norm):
        return np.zeros_like(vector, dtype=float)
    return vector / norm


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity between two 1-D vectors (0..1 range expected)."""
    a_1d = np.asarray(a, dtype=float).reshape(-1)
    b_1d = np.asarray(b, dtype=float).reshape(-1)
    na, nb = float(np.linalg.norm(a_1d)), float(np.linalg.norm(b_1d))
    if na == 0 or nb == 0:
        return 0.0
    value = float(np.dot(a_1d, b_1d) / (na * nb))
    if np.isnan(value):
        return 0.0
    return float(max(0.0, min(1.0, value)))  # embeddings are not negative-clipped here


def similarity_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """(n, d) x (m, d) -> (n, m) cosine-similarity matrix."""
    a_norm = np.asarray(a, dtype=float)
    b_norm = np.asarray(b, dtype=float)
    a_norm = a_norm / np.maximum(np.linalg.norm(a_norm, axis=1, keepdims=True), 1e-9)
    b_norm = b_norm / np.maximum(np.linalg.norm(b_norm, axis=1, keepdims=True), 1e-9)
    mat = a_norm @ b_norm.T
    return np.where(np.isnan(mat), 0.0, mat)


def avg_pool(embeddings: np.ndarray) -> np.ndarray:
    """Average-pool a (n, d) matrix into a single (d,) vector."""
    if embeddings.size == 0:
        return np.zeros(0, dtype=float)
    pooled = np.mean(embeddings, axis=0)
    if np.isnan(pooled).any():
        pooled = np.nan_to_num(pooled)
    return pooled