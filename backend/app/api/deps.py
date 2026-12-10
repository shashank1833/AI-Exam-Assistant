"""Shared FastAPI dependencies (re-exported for clean routes)."""
from app.core.security import get_current_user, oauth2_scheme, require_admin
from app.db.database import get_db

__all__ = ["get_current_user", "require_admin", "get_db", "oauth2_scheme"]