"""Logging (10.14): one JSON object per line, to stderr and a daily-rotated file kept 30 days.
Never logs request bodies, passwords, tokens or amounts: only what happened and where."""

from __future__ import annotations

import json
import logging
import logging.handlers
import time

from ledger import config

_SKIP = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)), "level": record.levelname,
               "logger": record.name, "msg": record.getMessage()}
        out.update({k: v for k, v in record.__dict__.items() if k not in _SKIP and not k.startswith("_")})
        if record.exc_info:
            out["error"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


def setup() -> None:
    s = config.settings()
    root = logging.getLogger()
    if getattr(root, "_ledger", False):
        return
    root.setLevel(s.log_level)
    fmt = JsonFormatter()
    err = logging.StreamHandler()
    err.setFormatter(fmt)
    root.addHandler(err)
    if s.env != "test":
        s.log_dir.mkdir(parents=True, exist_ok=True)
        f = logging.handlers.TimedRotatingFileHandler(s.log_dir / "ledger.log", when="midnight", backupCount=30,
                                                      utc=True)
        f.setFormatter(fmt)
        root.addHandler(f)
    root._ledger = True  # type: ignore[attr-defined]
