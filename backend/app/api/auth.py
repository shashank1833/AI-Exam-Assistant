"""Authentication endpoints."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import audit_event
from app.core.rate_limiter import RateLimit
from app.core.security import decode_token, get_current_user, oauth2_scheme, revoke_token
from app.db.database import get_db
from app.db.models import User
from app.db.schemas import LoginRequest, RegisterRequest, TokenResponse, UserResponse
from app.services.auth_service import (
    AuthError,
    DuplicateEmailError,
    InvalidCredentialsError,
    authenticate,
    issue_token,
    register_user,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["Authentication"])


def _token_response(user: User) -> TokenResponse:
    return TokenResponse(access_token=issue_token(user), user=UserResponse.model_validate(user))


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(RateLimit(times=get_settings().RATE_LIMIT_REGISTER_PER_MINUTE, seconds=60, scope="auth:register"))],
)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    """Create a candidate account and return an access token."""
    try:
        user = register_user(
            db, name=payload.name, email=payload.email, password=payload.password, role=payload.role
        )
    except DuplicateEmailError as exc:
        audit_event("auth.register", actor_email=payload.email, outcome="failure", detail="duplicate_email")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except AuthError as exc:
        audit_event("auth.register", actor_email=payload.email, outcome="failure", detail=str(exc))
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    audit_event("auth.register", actor_id=user.id, actor_email=user.email, outcome="success")
    return _token_response(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(RateLimit(times=get_settings().RATE_LIMIT_LOGIN_PER_MINUTE, seconds=60, scope="auth:login"))],
)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    """Authenticate with email + password and return a JWT access token."""
    try:
        user = authenticate(db, email=payload.email, password=payload.password)
    except InvalidCredentialsError as exc:
        audit_event("auth.login", actor_email=payload.email, outcome="failure", detail="invalid_credentials")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    audit_event("auth.login", actor_id=user.id, actor_email=user.email, outcome="success")
    return _token_response(user)


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rotate the current JWT: revoke the old jti and issue a fresh token."""
    if token:
        payload = decode_token(token)
        revoke_token(payload.get("jti", ""), payload.get("exp"), db=db)
    audit_event("auth.token.refresh", actor_id=current_user.id, actor_email=current_user.email)
    return _token_response(current_user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Revoke the current JWT session."""
    if token:
        payload = decode_token(token)
        revoke_token(payload.get("jti", ""), payload.get("exp"), db=db)
    audit_event("auth.logout", actor_id=current_user.id, actor_email=current_user.email)


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)):
    """Return the authenticated user's profile."""
    return UserResponse.model_validate(current_user)