"""Lightweight versioned database migration runner with upgrade and rollback support.

Usage:
    python -m app.db.migrations status
    python -m app.db.migrations upgrade
    python -m app.db.migrations downgrade --target 0
"""
from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from typing import Callable

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.db import database

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    upgrade_fn: Callable[[Engine], None]
    downgrade_fn: Callable[[Engine], None]


def _upgrade_0001(engine: Engine) -> None:
    from app.db import models  # noqa: F401
    from app.db.database import Base

    Base.metadata.create_all(bind=engine)


def _downgrade_0001(engine: Engine) -> None:
    from app.db import models  # noqa: F401
    from app.db.database import Base

    Base.metadata.drop_all(bind=engine)


MIGRATIONS: list[Migration] = [
    Migration(
        version=1,
        name="0001_initial_schema",
        upgrade_fn=_upgrade_0001,
        downgrade_fn=_downgrade_0001,
    ),
]


def _ensure_migrations_table(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, "
                "name TEXT NOT NULL, "
                "applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
                ")"
            )
        )


def applied_versions(engine: Engine | None = None) -> list[int]:
    eng = engine or database.engine
    _ensure_migrations_table(eng)
    with eng.connect() as conn:
        rows = conn.execute(text("SELECT version FROM schema_migrations ORDER BY version")).fetchall()
    return [int(r[0]) for r in rows]


def upgrade(engine: Engine | None = None, target: int | None = None) -> list[int]:
    eng = engine or database.engine
    _ensure_migrations_table(eng)
    applied = set(applied_versions(eng))
    newly_applied: list[int] = []
    for mig in MIGRATIONS:
        if target is not None and mig.version > target:
            continue
        if mig.version in applied:
            continue
        mig.upgrade_fn(eng)
        with eng.begin() as conn:
            conn.execute(
                text("INSERT INTO schema_migrations (version, name) VALUES (:v, :n)"),
                {"v": mig.version, "n": mig.name},
            )
        newly_applied.append(mig.version)
        logger.info("Applied migration %04d (%s)", mig.version, mig.name)
    return newly_applied


def downgrade(engine: Engine | None = None, target: int = 0) -> list[int]:
    eng = engine or database.engine
    _ensure_migrations_table(eng)
    applied = set(applied_versions(eng))
    rolled_back: list[int] = []
    for mig in reversed(MIGRATIONS):
        if mig.version <= target or mig.version not in applied:
            continue
        mig.downgrade_fn(eng)
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM schema_migrations WHERE version = :v"), {"v": mig.version})
        rolled_back.append(mig.version)
        logger.info("Rolled back migration %04d (%s)", mig.version, mig.name)
    return rolled_back


def main() -> None:
    parser = argparse.ArgumentParser(description="Database schema migration tool.")
    parser.add_argument("command", choices=["status", "upgrade", "downgrade"])
    parser.add_argument("--target", type=int, default=None)
    args = parser.parse_args()

    if args.command == "status":
        applied = applied_versions()
        print(f"Applied migrations: {applied}")
    elif args.command == "upgrade":
        res = upgrade(target=args.target)
        print(f"Upgraded migrations: {res}")
    elif args.command == "downgrade":
        res = downgrade(target=0 if args.target is None else args.target)
        print(f"Rolled back migrations: {res}")


if __name__ == "__main__":
    main()
