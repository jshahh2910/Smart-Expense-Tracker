"""Server commands.

  python -m ledger.cli serve [--port 8000]   run the API
  python -m ledger.cli migrate               bring the database structure up to date
  python -m ledger.cli jobs                  run scheduled work that's due (cron: every 15 minutes)
  python -m ledger.cli backup                write a backup now
"""

from __future__ import annotations

import argparse
import json

from ledger import logs


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="ledger")
    sub = p.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    sub.add_parser("migrate")
    sub.add_parser("jobs")
    sub.add_parser("backup")
    args = p.parse_args(argv)
    logs.setup()
    from ledger.services import telemetry

    telemetry.setup()
    if args.cmd == "serve":
        import uvicorn

        uvicorn.run("ledger.api.app:app", host=args.host, port=args.port, proxy_headers=False)
    elif args.cmd == "migrate":
        from ledger.store import database

        database.migrate()
        print("Database is up to date.")
    elif args.cmd == "jobs":
        from ledger import jobs

        print(json.dumps(jobs.run_all(), default=str))
    elif args.cmd == "backup":
        from ledger import jobs

        print(jobs.backup(force=True))


if __name__ == "__main__":
    main()
