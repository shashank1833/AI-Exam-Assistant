"""Input validation helpers used across services and API routes."""
from __future__ import annotations

import re

from app.core.config import get_settings

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
AUDIO_MAGIC = {
    "wav": (b"RIFF", b"WAVE"),
    "flac": (b"fLaC",),
    "aiff": (b"FORM",),
    "aiff-c": (b"FORM",),
}


def normalize_email(email: str) -> str:
    return email.strip().lower()


def is_valid_email(email: str) -> bool:
    return bool(EMAIL_RE.match(email or ""))


def validate_password_strength(password: str) -> str | None:
    """Return an error message or None when the password is acceptable."""
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 72:
        return "Password must not exceed 72 characters."
    return None


def assert_answer_length(text: str) -> None:
    limit = get_settings().MAX_ANSWER_CHARS
    if len(text) > limit:
        raise ValueError(f"Answer exceeds the maximum length of {limit} characters.")


def validate_audio_payload(data: bytes, declared_format: str) -> str | None:
    """Return an error message or None when the payload passes basic checks."""
    if not data:
        return "Empty audio payload."
    if len(data) > get_settings().MAX_AUDIO_UPLOAD_BYTES:
        return f"Audio payload exceeds {get_settings().MAX_AUDIO_UPLOAD_BYTES} bytes."
    magic = AUDIO_MAGIC.get(declared_format)
    if magic is not None and not all(m in data[:64] for m in magic):
        return f"File content does not look like {declared_format.upper()} audio."
    return None