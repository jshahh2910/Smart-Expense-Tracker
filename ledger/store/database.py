"""The database connection, sessions, and migrations.

One engine per process, with a connection pool (6.6: no new connection per call). Structure changes
are Alembic migrations in ledger/store/migrations; `migrate()` brings any database up to date and
runs at start-up unless LEDGER_AUTO_MIGRATE=0.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from ledger import config

MIGRATIONS = Path(__file__).resolve().parent / "migrations"

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def _sqlite_pragmas(dbapi_conn, _record) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys = ON")
    cur.execute("PRAGMA journal_mode = WAL")
    cur.execute("PRAGMA busy_timeout = 10000")
    cur.close()


def engine() -> Engine:
    global _engine, _factory
    if _engine is None:
        url = config.settings().database_url
        kwargs: dict = {"pool_pre_ping": True}
        if url.startswith("sqlite"):
            path = url.split("///", 1)[-1]
            if path and path != ":memory:":
                Path(path).parent.mkdir(parents=True, exist_ok=True)
            kwargs["connect_args"] = {"check_same_thread": False, "timeout": 10}
        elif ":6543/" in url:
            # Supabase's transaction pooler (port 6543) can't keep prepared statements between queries.
            kwargs["connect_args"] = {"prepare_threshold": None}
            kwargs["pool_size"], kwargs["max_overflow"] = 5, 5
        _engine = create_engine(url, **kwargs)
        if url.startswith("sqlite"):
            event.listen(_engine, "connect", _sqlite_pragmas)
        _factory = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def reset() -> None:
    """Forget the engine (tests switch databases)."""
    global _engine, _factory
    if _engine is not None:
        _engine.dispose()
    _engine = _factory = None


def new_session() -> Session:
    engine()
    assert _factory is not None
    return _factory()


@contextmanager
def session_scope() -> Iterator[Session]:
    """A unit of work: committed if the block finishes, rolled back if it raises."""
    db = new_session()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def alembic_config():
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.set_main_option("sqlalchemy.url", config.settings().database_url.replace("%", "%%"))
    return cfg


def migrate() -> None:
    """Bring the database's structure up to date (a no-op when it already is)."""
    from alembic import command

    with engine().begin() as conn:
        cfg = alembic_config()
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    url = config.settings().database_url
    if url.startswith("sqlite:///"):
        try:
            os.chmod(url.split("///", 1)[1], 0o600)   # readable by this machine account only
        except OSError:
            pass
