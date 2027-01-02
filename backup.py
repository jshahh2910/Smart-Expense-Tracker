"""Copy Ledger's database to a dated backup file, safely, while the app keeps running.

Run from the project folder:   python3 backup.py            (keeps the newest 14)
                               python3 backup.py --keep 30 --dest /path/to/backups

It reads the database the app uses (LEDGER_DB, or data/ledger.db) through SQLite's own
backup API, so a copy taken mid-save is still a whole, consistent database. Each copy is
checked with PRAGMA integrity_check before it gets its final name; a failed copy is removed
and the command exits with an error, so a cron job or systemd timer notices.

Backups hold everyone's expenses: the folder is made private to this machine account
(700) and each file is readable by its owner only (600). Keep a second copy somewhere
else too (another disk or an encrypted cloud folder); a backup on the same disk does not
survive that disk.

Restore: stop the app, copy a backup over the database file, delete any ledger.db-wal and
ledger.db-shm beside it, then start the app.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

import db

PREFIX = "ledger-"


def _stamp() -> str:
    ns = time.time_ns()
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(ns // 1_000_000_000)) + f"-{ns // 1000 % 1_000_000:06d}"


def integrity(path: Path) -> str:
    with closing(sqlite3.connect(path)) as con:
        return con.execute("PRAGMA integrity_check").fetchone()[0]


def backup(dest_dir: Path | None = None, keep: int = 14) -> Path:
    """Write one checked copy of the database into dest_dir and return its path."""
    if keep < 1:
        raise ValueError("keep must be at least 1")
    src = db.db_path()
    if not src.is_file():
        raise FileNotFoundError(f"No database at {src}")
    dest_dir = Path(dest_dir) if dest_dir else src.parent / "backups"
    dest_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(dest_dir, 0o700)

    target = dest_dir / f"{PREFIX}{_stamp()}.db"
    part = target.with_name(target.name + ".part")
    try:
        # Read-only, so a backup can never change or migrate the live database.
        with closing(sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as live, \
             closing(sqlite3.connect(part)) as copy:
            live.backup(copy)
        ok = integrity(part)   # reopened from disk, so this checks what was actually written
        if ok != "ok":
            raise RuntimeError(f"The copy failed its integrity check: {ok}")
        os.chmod(part, 0o600)
        part.rename(target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise

    for old in sorted(dest_dir.glob(f"{PREFIX}*.db"))[:-keep]:
        old.unlink(missing_ok=True)
    return target


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Back up Ledger's database.")
    ap.add_argument("--dest", type=Path, help="folder for backups (default: backups/ beside the database)")
    ap.add_argument("--keep", type=int, default=14, help="how many backups to keep (default 14)")
    args = ap.parse_args(argv)
    try:
        path = backup(args.dest, args.keep)
    except Exception as exc:   # a short message for cron mail; no data is printed
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 1
    print(f"Backed up to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
