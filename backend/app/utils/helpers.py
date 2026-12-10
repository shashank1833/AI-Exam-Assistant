"""Small shared helpers."""
from __future__ import annotations

import math
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def round2(value: float | None) -> float | None:
    if value is None:
        return None
    return round(float(value), 2)


def parse_bool(value: str | bool | None, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def percentage(obtained: float, total: float) -> float | None:
    if not total:
        return None
    return round((obtained / total) * 100.0, 2)


def safe_float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def is_nan(value: float | None) -> bool:
    return value is not None and math.isnan(value)