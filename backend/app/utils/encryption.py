"""Fernet-based encryption for sensitive stored data.

The key comes from the ``FERNET_KEY`` environment variable (base64-encoded
32-byte value). When it is absent in a development environment, a key is
generated and persisted to ``FERNET_KEY_FILE`` so that previously encrypted
values remain decryptable across restarts. Never commit a real key.
"""
from __future__ import annotations

import base64
import logging
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def _load_or_create_key() -> str:
    settings = get_settings()
    if settings.FERNET_KEY:
        return settings.FERNET_KEY

    key_file = Path(settings.FERNET_KEY_FILE)
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()

    # Check legacy path for backward compatibility if default path is configured
    if settings.FERNET_KEY_FILE in ("secrets/fernet.key", "data/fernet.key"):
        legacy_file = Path("data/fernet.key")
        if legacy_file.exists():
            return legacy_file.read_text(encoding="utf-8").strip()

    if settings.is_production:
        raise RuntimeError(
            "FERNET_KEY is not set. Set FERNET_KEY in the environment for production deployments."
        )

    key = Fernet.generate_key().decode("ascii")
    key_file.parent.mkdir(parents=True, exist_ok=True)
    key_file.write_text(key, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except Exception:
        pass
    logger.warning(
        "Generated a new Fernet key at %s. Copy it into FERNET_KEY for persistence across environments.",
        key_file,
    )
    return key


def _fernet() -> Fernet:
    raw = _load_or_create_key()
    if raw.endswith("="):
        encoded = raw.encode("ascii")
    else:
        # allow users to paste base64 without padding
        encoded = base64.urlsafe_b64encode(raw.encode("utf-8").ljust(32, b"=")[:32])
    return Fernet(encoded)


class EncryptionService:
    """Symmetric encryption/decryption of UTF-8 strings."""

    def encrypt(self, plaintext: str) -> str:
        if not plaintext:
            return plaintext
        return _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        if not token:
            return token
        try:
            return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError, UnicodeDecodeError) as exc:
            raise ValueError("Unable to decrypt value; the key may have changed.") from exc

    @staticmethod
    def generate_key() -> str:
        return Fernet.generate_key().decode("ascii")


def generate_fernet_key() -> str:
    return Fernet.generate_key().decode("ascii")


# Convenience singleton
encryption_service = EncryptionService()