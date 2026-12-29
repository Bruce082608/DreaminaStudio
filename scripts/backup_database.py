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
from contextlib import closing, contextmanager
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time


SNAPSHOT = re.compile(r"dreamina_state-[0-9]{8}-[0-9]{6}(?:_[0-9]{6})?\.sqlite3")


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


@contextmanager
def backup_lock(directory: Path):
    # One publisher/rotator per destination. Closing the descriptor (also on a
    # crash) releases the OS lock. Never unlink an inode another job can lock.
    with (directory / ".dreamina-backup.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise OSError("cannot lock backup directory, check for another backup job") from exc
        yield


def has_sidecars(path: Path) -> bool:
    return any(Path(str(path) + suffix).exists() for suffix in ("-journal", "-wal", "-shm"))


def copy_snapshot(source: Path, temp: Path) -> None:
    # mode=ro prevents a disappeared source from being recreated as an empty DB.
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader:
        reader.execute("BEGIN")
        if not reader.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
            raise sqlite3.DatabaseError("refusing to rotate backups for an uninitialized database")
        temp.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(temp)) as writer:
            reader.backup(writer)
            # A running WAL source must still produce a standalone file.
            writer.execute("PRAGMA journal_mode=DELETE").fetchone()
            if writer.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise sqlite3.DatabaseError("snapshot did not pass SQLite quick_check")
    if has_sidecars(temp):
        raise sqlite3.DatabaseError("snapshot still has a SQLite sidecar")
    with temp.open("r+b") as output:
        os.fsync(output.fileno())


def publish(temp: Path, directory: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for index in range(1_000_000):
        suffix = f"_{index:06d}" if index else ""
        destination = directory / f"dreamina_state-{stamp}{suffix}.sqlite3"
        if has_sidecars(destination):
            continue
        try:
            if os.name == "nt":
                # Windows rename fails on collision. POSIX rename replaces a
                # prior snapshot, so use an exclusive hard link there instead.
                temp.rename(destination)
            else:
                os.link(temp, destination)
                fd = os.open(directory, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        except FileExistsError:
            continue
        return destination
    raise OSError("no unused backup name")


def rotate(source: Path, destination: Path, keep: int) -> None:
    # Always keep the snapshot we just verified, even across clock rollback.
    previous = [
        path for path in destination.parent.iterdir()
        if SNAPSHOT.fullmatch(path.name) and path != destination
        and not path.is_symlink() and path.is_file()
        and not path.samefile(source) and not has_sidecars(path)
    ]
    previous.sort(key=lambda path: (path.stat().st_mtime_ns, path.name), reverse=True)
    for oldest in previous[keep - 1:]:
        oldest.unlink()
        print(f"pruned old backup {oldest}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", type=int, default=int(os.getenv("DREAMINA_BACKUP_KEEP", "7")))
    parser.add_argument(
        "--target",
        default=os.getenv("DREAMINA_BACKUP_DIR", "backend/backups"),
    )
    args = parser.parse_args()

    if args.keep < 1:
        print("error: --keep must be at least 1", file=sys.stderr)
        return 1
    source = resolve_database_path()
    if not source.is_file():
        print(f"error: database not found at {source}", file=sys.stderr)
        return 1

    target_dir = Path(args.target).expanduser().resolve()
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        with backup_lock(target_dir):
            with tempfile.TemporaryDirectory(prefix=".copy-", dir=target_dir) as staging:
                temp = Path(staging) / "snapshot.sqlite3"
                copy_snapshot(source, temp)
                destination = publish(temp, target_dir)
            rotate(source, destination, args.keep)
            print(f"backup complete: {destination} ({destination.stat().st_size} bytes)")
    except (OSError, sqlite3.Error) as exc:
        print(f"backup failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
