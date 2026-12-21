"""Structured application logging.

Log messages never contain passwords, JWT tokens, encryption keys or
unnecessarily sensitive candidate data.
"""
import logging
import sys
from logging.config import dictConfig

from app.core.config import get_settings

_LOGCONFIG = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "default": {
            "format": "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            "datefmt": "%Y-%m-%dT%H:%M:%S",
        }
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "stream": sys.stdout, "formatter": "default"}
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "uvicorn": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "sqlalchemy.engine": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}


def setup_logging(level: str | None = None) -> None:
    settings = get_settings()
    log_level = (level or settings.LOG_LEVEL or "INFO").upper()
    _LOGCONFIG["root"]["level"] = log_level
    dictConfig(_LOGCONFIG)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


_audit_logger = logging.getLogger("security.audit")


def audit_event(
    action: str,
    *,
    actor_id: int | str | None = None,
    actor_email: str | None = None,
    target: str | None = None,
    outcome: str = "success",
    detail: str | None = None,
) -> None:
    """Emit a structured security audit log without sensitive credentials or tokens."""
    _audit_logger.info(
        "AUDIT action=%s outcome=%s actor_id=%s actor_email=%s target=%s detail=%s",
        action,
        outcome,
        actor_id if actor_id is not None else "-",
        actor_email or "-",
        target or "-",
        detail or "-",
    )