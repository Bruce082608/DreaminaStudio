#!/usr/bin/env python3
"""Online SQLite backup for Dreamina Studio.

Uses SQLite's backup API (safe against a running writer) and keeps a bounded
number of timestamped copies.

Usage:
    python scripts/backup_database.py [--keep N] [--target DIR]

Defaults:
    --keep   7
    --target backend/backups  (or DREAMINA_BACKUP_DIR if set)

The database path follows the same resolution as the backend
(DREAMINA_DATABASE_URL sqlite:///... or DREAMINA_DATA_DIR/dreamina_state.sqlite3).
"""
import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path


def resolve_database_path() -> Path:
    database_url = os.getenv("DREAMINA_DATABASE_URL", "").strip()
    if database_url:
        if not database_url.startswith("sqlite:///"):
            raise SystemExit("only sqlite:/// DREAMINA_DATABASE_URL values are supported")
        return Path(database_url.removeprefix("sqlite:///")).expanduser().resolve()
    data_dir = Path(
        os.getenv(
            "DREAMINA_DATA_DIR",
            Path(__file__).resolve().parent.parent / "backend" / "data",
        )
    ).expanduser()
    return (data_dir / "dreamina_state.sqlite3").resolve()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", type=int, default=int(os.getenv("DREAMINA_BACKUP_KEEP", "7")))
    parser.add_argument(
        "--target",
        default=os.getenv("DREAMINA_BACKUP_DIR", "backend/backups"),
    )
    args = parser.parse_args()

    source = resolve_database_path()
    if not source.is_file():
        print(f"error: database not found at {source}", file=sys.stderr)
        return 1

    target_dir = Path(args.target).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    destination = target_dir / f"dreamina_state-{stamp}.sqlite3"

    connection = sqlite3.connect(str(source))
    try:
        backup_connection = sqlite3.connect(str(destination))
        try:
            connection.backup(backup_connection)
        finally:
            backup_connection.close()
    finally:
        connection.close()

    backups = sorted(target_dir.glob("dreamina_state-*.sqlite3"))
    while len(backups) > max(1, args.keep):
        oldest = backups.pop(0)
        oldest.unlink()
        print(f"pruned old backup {oldest}")

    print(f"backup complete: {destination} ({destination.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
