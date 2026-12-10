"""Authentication business logic."""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password, verify_password
from app.db.models import User

logger = logging.getLogger(__name__)


class AuthError(Exception):
    """Base class for authentication failures."""


class DuplicateEmailError(AuthError):
    pass


class InvalidCredentialsError(AuthError):
    pass


def register_user(
    db: Session, *, name: str, email: str, password: str, role: str = "candidate"
) -> User:
    normalized = email.strip().lower()
    existing = db.query(User).filter(User.email == normalized).one_or_none()
    if existing:
        raise DuplicateEmailError("An account with this email already exists.")
    try:
        password_hash = hash_password(password)
    except ValueError as exc:
        raise AuthError(str(exc)) from exc
    user = User(name=name.strip(), email=normalized, password_hash=password_hash, role=role)
    db.add(user)
    db.commit()
    db.refresh(user)
    logger.info("Registered user %s (email=%s, role=%s)", user.id, user.email, user.role)
    return user


def authenticate(db: Session, *, email: str, password: str) -> User:
    normalized = email.strip().lower()
    user = db.query(User).filter(User.email == normalized).one_or_none()
    if user is None or not verify_password(password, user.password_hash):
        logger.warning("Failed login attempt for email=%s", normalized)
        raise InvalidCredentialsError("Invalid email or password.")
    if not user.is_active:
        raise InvalidCredentialsError("This account is disabled.")
    return user


def issue_token(user: User) -> str:
    return create_access_token(user.id, user.role)