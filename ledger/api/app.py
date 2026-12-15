"""The FastAPI application. Run: `.venv/bin/uvicorn ledger.api.app:app --reload`."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from ledger import __version__, config, logs
from ledger.api.deps import CLIENT_HEADER
from ledger.api.routes import analytics, auth, data, expenses, plans, setup, social
from ledger.services import telemetry
from ledger.store import database

log = logging.getLogger("ledger")


def create_app() -> FastAPI:
    s = config.settings()
    logs.setup()
    telemetry.setup()
    app = FastAPI(title="Ledger", version=__version__,
                  docs_url=None if s.env == "production" else "/docs", redoc_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=list(s.api_origins), allow_credentials=True,
                       allow_methods=["*"], allow_headers=["Authorization", "Content-Type", CLIENT_HEADER])

    @app.middleware("http")
    async def headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Cache-Control", "no-store")
        if s.cookie_secure:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains")
        return resp

    @app.exception_handler(OperationalError)
    async def db_error(request: Request, exc: OperationalError):     # 6.8
        log.exception("database error on %s", request.url.path)
        return JSONResponse({"detail": "Couldn't save. Try again in a moment."}, status_code=503)

    @app.get("/health")
    def health() -> dict:                                              # 10.16
        with database.engine().connect() as c:
            c.exec_driver_sql("SELECT 1")
        return {"status": "ok", "version": __version__}

    for r in (auth.router, social.router, data.router, expenses.router, analytics.router, setup.router,
              plans.router):
        app.include_router(r, prefix="/api")

    if s.auto_migrate:
        database.migrate()
    return app


app = create_app() if __name__ != "__main__" and config.settings().env != "test" else None
