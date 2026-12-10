"""Encryption service tests."""
import pytest

from app.utils.encryption import EncryptionService, generate_fernet_key


def test_round_trip():
    service = EncryptionService()
    secret = "sensitive-candidate-data-123"
    token = service.encrypt(secret)
    assert token != secret
    assert service.decrypt(token) == secret


def test_empty_string_passthrough():
    service = EncryptionService()
    assert service.encrypt("") == ""
    assert service.decrypt("") == ""


def test_generate_key_is_urlsafe_base64():
    key = generate_fernet_key()
    assert key.endswith("=")
    assert len(key) > 40


def test_decrypt_with_wrong_key_fails():
    service_a = EncryptionService()
    service_b = EncryptionService()
    token = service_a.encrypt("top secret")
    with pytest.raises(ValueError):
        service_b.decrypt("corrupted!")

    # key rotation: use a second key within a fresh Fernet instance
    from cryptography.fernet import Fernet

    other = Fernet(generate_fernet_key().encode())
    with pytest.raises(Exception):
        other.decrypt(token.encode())