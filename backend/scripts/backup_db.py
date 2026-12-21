"""Online SQLite database backup and restore utility.

Uses Python's sqlite3.Connection.backup() so backups are consistent even while
the FastAPI server is running in WAL mode.

Usage:
    python scripts/backup_db.py backup --db data/exam_assistant.db --out backups/
    python scripts/backup_db.py restore --backup backups/exam_assistant_20261220_120000.db --db data/exam_assistant.db
"""
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def backup_sqlite(db_path: Path, out_dir: Path) -> Path:
    if not db_path.exists():
        raise FileNotFoundError(f"Database file not found: {db_path}")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest = out_dir / f"{db_path.stem}_{stamp}{db_path.suffix}"
    with sqlite3.connect(str(db_path)) as src, sqlite3.connect(str(dest)) as dst:
        src.backup(dst)
    return dest


def restore_sqlite(backup_path: Path, db_path: Path) -> Path:
    if not backup_path.exists():
        raise FileNotFoundError(f"Backup file not found: {backup_path}")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(backup_path)) as src, sqlite3.connect(str(db_path)) as dst:
        src.backup(dst)
    return db_path


def main() -> None:
    parser = argparse.ArgumentParser(description="SQLite online backup and restore.")
    sub = parser.add_subparsers(dest="command", required=True)

    b = sub.add_parser("backup")
    b.add_argument("--db", type=Path, default=Path("data/exam_assistant.db"))
    b.add_argument("--out", type=Path, default=Path("backups"))

    r = sub.add_parser("restore")
    r.add_argument("--backup", type=Path, required=True)
    r.add_argument("--db", type=Path, default=Path("data/exam_assistant.db"))

    args = parser.parse_args()
    if args.command == "backup":
        dest = backup_sqlite(args.db, args.out)
        print(f"Backup written to {dest}")
    elif args.command == "restore":
        dest = restore_sqlite(args.backup, args.db)
        print(f"Restored database to {dest}")


if __name__ == "__main__":
    main()
