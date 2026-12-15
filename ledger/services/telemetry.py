"""Error reports (Sentry) and product analytics (PostHog). Both are off unless their key is set.

Privacy rules, enforced here rather than left to each call:
  * Sentry gets the error and where it happened. Request bodies, cookies, headers, query strings,
    the user's email and IP are stripped before anything leaves the server.
  * PostHog gets event names (signed_up, expense_added) with an anonymous id: a hash of the user id
    keyed with the server's secret, so it can't be traced back. Only properties on the allow-list
    are sent, and amounts, descriptions, notes and names are never on it.
"""

from __future__ import annotations

import hashlib
import hmac
import logging

from ledger import __version__, config

log = logging.getLogger("ledger.telemetry")
ALLOWED_PROPS = {"client", "platform", "method", "kind", "count", "stage", "period", "source", "currency"}
_posthog = None


def _scrub(event: dict, _hint: dict) -> dict:
    req = event.get("request") or {}
    for k in ("data", "cookies", "headers", "query_string", "env"):
        req.pop(k, None)
    if "url" in req:
        req["url"] = req["url"].split("?", 1)[0]
    user = event.get("user") or {}
    event["user"] = {"id": user["id"]} if "id" in user else {}
    for frame_list in (e.get("stacktrace", {}).get("frames", []) for e in event.get("exception", {}).get("values", [])):
        for frame in frame_list:
            frame.pop("vars", None)            # local variables could hold amounts or passwords
    return event


def setup() -> None:
    s = config.settings()
    if s.sentry_dsn:
        import sentry_sdk

        sentry_sdk.init(dsn=s.sentry_dsn, environment=s.env, release=f"ledger@{__version__}",
                        send_default_pii=False, include_local_variables=False, before_send=_scrub,
                        traces_sample_rate=0.1 if s.env == "production" else 0.0)
        log.info("error reporting on")
    global _posthog
    if s.posthog_key and _posthog is None:
        from posthog import Posthog

        _posthog = Posthog(s.posthog_key, host=s.posthog_host, disable_geoip=True, privacy_mode=True)
        import atexit

        atexit.register(shutdown)              # send what's queued before the process ends
        log.info("analytics on")


def anonymous_id(user_id: int) -> str:
    key = config.settings().secret_key.encode()
    return hmac.new(key, f"user:{user_id}".encode(), hashlib.sha256).hexdigest()[:32]


def track(user_id: int, event: str, **props) -> None:
    """Record that something happened. Never raises: analytics must not break the app."""
    if _posthog is None:
        return
    try:
        _posthog.capture(event, distinct_id=anonymous_id(user_id),
                         properties={k: v for k, v in props.items() if k in ALLOWED_PROPS})
    except Exception:
        log.warning("analytics event dropped")


def shutdown() -> None:
    if _posthog is not None:
        _posthog.shutdown()
