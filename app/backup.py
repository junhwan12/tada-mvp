"""Consistent SQLite snapshots: python -m app.backup create|restore."""

import argparse
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def snapshot(source: Path, target: Path) -> Path:
    """Copy a database that may be in use, and keep the copy only if it is intact."""
    if not source.is_file():
        raise FileNotFoundError(f"Database not found: {source}")
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    partial.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(source, timeout=5)) as origin, closing(sqlite3.connect(partial)) as copy:
            origin.backup(copy)
            result = copy.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"Integrity check failed: {result}")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return target


def timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def create(database: Path, directory: Path, keep: int) -> Path:
    created = snapshot(database, directory / f"tada-{timestamp()}.sqlite3")
    for old in sorted(directory.glob("tada-*.sqlite3"))[:-keep]:
        old.unlink()
    return created


def restore(file: Path, database: Path) -> None:
    if not file.is_file():
        raise FileNotFoundError(f"Backup not found: {file}")
    # A journal left by a killed app belongs to the old file and would damage the restored one.
    for suffix in ("-journal", "-wal", "-shm"):
        database.with_name(database.name + suffix).unlink(missing_ok=True)
    snapshot(file, database)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("create", help="write a new snapshot and drop the oldest ones")
    make.add_argument("directory", type=Path)
    make.add_argument("--keep", type=int, default=14)
    load = commands.add_parser("restore", help="replace the database; stop the app first")
    load.add_argument("file", type=Path)
    options = parser.parse_args()
    database = Path(os.getenv("TADA_DB_PATH", "data/tada.sqlite3"))
    if options.command == "restore":
        restore(options.file, database)
        print(database)
    else:
        if options.keep < 1:
            parser.error("--keep must be at least 1")
        print(create(database, options.directory, options.keep))


if __name__ == "__main__":
    main()
