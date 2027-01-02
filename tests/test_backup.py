"""backup.py: a checked, private copy of the database, and old copies pruned.

Every test works on a throwaway database in tmp_path; the real data/ledger.db is never opened.
"""

from __future__ import annotations

import os
import sqlite3
import stat
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import backup  # noqa: E402
import db  # noqa: E402


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    path = tmp_path / "data" / "ledger.db"
    monkeypatch.setenv("LEDGER_DB", str(path))
    uid = db.create_user("asha@example.com", "Asha Rao", "x")
    db.add_expense(uid, 450, "Transport", "Cab to work", date.today(), "UPI")
    db.add_expense(uid, 1850, "Groceries", "Big basket order", date.today(), "Card")
    return path


def _rows(path: Path) -> list[tuple]:
    with sqlite3.connect(path) as con:
        return con.execute("SELECT description, amount_paise FROM expenses ORDER BY id").fetchall()


def test_copy_has_the_same_expenses(tmp_db):
    out = backup.backup()
    assert out.parent == tmp_db.parent / "backups"
    assert _rows(out) == _rows(tmp_db)
    with sqlite3.connect(out) as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION


def test_copy_and_folder_are_private(tmp_db):
    out = backup.backup()
    assert stat.S_IMODE(os.stat(out).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(out.parent).st_mode) == 0o700


def test_no_part_file_is_left_behind(tmp_db):
    out = backup.backup()
    assert list(out.parent.glob("*.part")) == []


def test_keeps_only_the_newest(tmp_db, tmp_path):
    dest = tmp_path / "elsewhere"
    made = [backup.backup(dest, keep=3) for _ in range(5)]
    left = sorted(dest.glob("ledger-*.db"))
    assert left == sorted(made[-3:])


def test_copy_taken_while_the_app_writes_is_whole(tmp_db):
    # An open write transaction on the live database: the backup still reads the last commit.
    con = sqlite3.connect(tmp_db)
    con.execute("BEGIN IMMEDIATE")
    con.execute("UPDATE expenses SET description = 'half written'")
    try:
        out = backup.backup()
    finally:
        con.rollback()
        con.close()
    assert [d for d, _ in _rows(out)] == ["Cab to work", "Big basket order"]


def test_backup_never_changes_the_live_database(tmp_db):
    before = tmp_db.read_bytes()
    backup.backup()
    assert tmp_db.read_bytes() == before


def test_missing_database_is_an_error_not_an_empty_backup(tmp_path, monkeypatch):
    monkeypatch.setenv("LEDGER_DB", str(tmp_path / "nothing-here.db"))
    with pytest.raises(FileNotFoundError):
        backup.backup(tmp_path / "b")
    assert not (tmp_path / "nothing-here.db").exists()
    assert not (tmp_path / "b").exists()


def test_a_failed_check_removes_the_copy(tmp_db, monkeypatch):
    monkeypatch.setattr(backup, "integrity", lambda path: "row 3 missing from index")
    with pytest.raises(RuntimeError, match="integrity"):
        backup.backup()
    assert list((tmp_db.parent / "backups").glob("*")) == []


def test_command_line_reports_failure_with_exit_code(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LEDGER_DB", str(tmp_path / "nothing-here.db"))
    assert backup.main(["--dest", str(tmp_path / "b")]) == 1
    assert "Backup failed" in capsys.readouterr().err


def test_command_line_success(tmp_db, capsys):
    assert backup.main(["--keep", "2"]) == 0
    assert "Backed up to" in capsys.readouterr().out
