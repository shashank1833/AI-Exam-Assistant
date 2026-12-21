"""Security utilities: password hashing and JWT-based authorization."""
from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.database import get_db
from app.db.models import RevokedToken, User

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/auth/login", auto_error=False)

BCRYPT_MAX_BYTES = 72
PASSWORD_MIN_LENGTH = 8


def hash_password(plain: str) -> str:
    if len(plain.encode("utf-8")) > BCRYPT_MAX_BYTES:
        raise ValueError("Password is too long.")
    if len(plain) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"Password must be at least {PASSWORD_MIN_LENGTH} characters.")
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(plain.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """Return True when plain matches hashed. Never raises on bad input."""
    try:
        if len(plain.encode("utf-8")) > BCRYPT_MAX_BYTES:
            return False
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


_REVOKED_TOKENS: dict[str, float] = {}
_REVOKED_LOCK = threading.Lock()


def revoke_token(jti: str, exp_timestamp: float | None = None, db: Session | None = None) -> None:
    """Persist a JWT ID as revoked until its expiry timestamp."""
    if not jti:
        return
    now = time.time()
    expiry = exp_timestamp if exp_timestamp is not None else now + 86400.0
    with _REVOKED_LOCK:
        expired = [k for k, v in _REVOKED_TOKENS.items() if v < now]
        for k in expired:
            _REVOKED_TOKENS.pop(k, None)
        _REVOKED_TOKENS[jti] = expiry

    if db is not None:
        _persist_revoked_jti(db, jti, expiry, now)


def _persist_revoked_jti(db: Session, jti: str, expiry: float, now: float) -> None:
    try:
        db.query(RevokedToken).filter(RevokedToken.expires_at < now).delete(synchronize_session=False)
        if db.get(RevokedToken, jti) is None:
            db.add(RevokedToken(jti=jti, expires_at=expiry))
        db.commit()
    except Exception:
        db.rollback()


def is_token_revoked(jti: str | None, db: Session | None = None) -> bool:
    if not jti:
        return False
    now = time.time()
    with _REVOKED_LOCK:
        exp = _REVOKED_TOKENS.get(jti)
        if exp is not None:
            if exp < now:
                _REVOKED_TOKENS.pop(jti, None)
            else:
                return True
    if db is not None:
        row = db.get(RevokedToken, jti)
        if row is not None:
            if row.expires_at < now:
                return False
            with _REVOKED_LOCK:
                _REVOKED_TOKENS[jti] = row.expires_at
            return True
    return False


def create_access_token(subject: str | int, role: str, expires_minutes: int | None = None) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    claims: dict[str, Any] = {
        "sub": str(subject),
        "role": role,
        "jti": str(uuid.uuid4()),
        "iat": now,
    }
    exp = now + timedelta(
        minutes=expires_minutes or settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )
    claims["exp"] = exp
    return jwt.encode(claims, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])


def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not token:
        raise credentials_exc
    try:
        payload = decode_token(token)
    except jwt.PyJWTError as exc:
        logger.info("JWT validation failed: %s", exc.__class__.__name__)
        raise credentials_exc from exc
    if is_token_revoked(payload.get("jti"), db=db):
        raise credentials_exc
    user_id = payload.get("sub")
    if not user_id:
        raise credentials_exc
    user = db.get(User, int(user_id))
    if user is None or not user.is_active:
        raise credentials_exc
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required.")
    return user