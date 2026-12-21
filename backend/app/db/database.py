"""SQLAlchemy engine, session factory and declarative base.

Uses SQLite by default. Architecture is PostgreSQL-compatible; switching
the production ``DATABASE_URL`` to a ``postgresql+psycopg`` URL requires
no code changes.
"""
from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


def _ensure_sqlite_dir(database_url: str) -> None:
    """Create the parent folder for file-based SQLite databases."""
    if database_url.startswith("sqlite:///"):
        path = database_url.replace("sqlite:///", "", 1)
        if path and path != ":memory:" and not path.startswith("file:"):
            Path(path).parent.mkdir(parents=True, exist_ok=True)


def _configure_sqlite_pragmas(dbapi_connection, connection_record):
    """Enable WAL mode, foreign keys, and optimize cache for concurrent SQLite access."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.execute("PRAGMA cache_size=-64000;")  # 64MB cache
        cursor.execute("PRAGMA foreign_keys=ON;")
    except Exception:
        pass
    finally:
        cursor.close()


def build_engine(database_url: str | None = None):
    settings = get_settings()
    url = database_url or settings.DATABASE_URL
    if url.startswith("sqlite"):
        from sqlalchemy.pool import StaticPool

        _ensure_sqlite_dir(url)
        connect_args = {"check_same_thread": False, "timeout": 15}
        kwargs = {"connect_args": connect_args}
        if ":memory:" in url:
            kwargs["poolclass"] = StaticPool
        eng = create_engine(url, **kwargs)
        if ":memory:" not in url:
            event.listen(eng, "connect", _configure_sqlite_pragmas)
        return eng

    # PostgreSQL / MySQL optimized production pool
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=20,
        max_overflow=10,
        pool_recycle=3600,
        pool_timeout=30,
    )


engine = build_engine()


def reset_engine(database_url: str | None = None) -> None:
    """Re-create the module-level engine (used by tests)."""
    global engine, SessionLocal
    engine.dispose()
    engine = build_engine(database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI dependency yielding a scoped database session with automatic rollback on error."""
    db: Session = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def create_tables() -> None:
    from app.db import models  # noqa: F401  (register all models)

    os.makedirs(Path(engine.url.database).parent if engine.url.database else ".", exist_ok=True)
    Base.metadata.create_all(bind=engine)


def drop_tables() -> None:
    from app.db import models  # noqa: F401

    Base.metadata.drop_all(bind=engine)