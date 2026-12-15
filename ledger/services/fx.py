"""Exchange rates (9.9): fetched once per day and currency pair, then kept in the database."""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal, InvalidOperation

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger import config
from ledger.store.models import FxRate

log = logging.getLogger(__name__)


class RateUnavailable(Exception):
    pass


def rate(db: Session, base: str, quote: str, day: date) -> str:
    """Units of `quote` for one unit of `base` on `day`, as a decimal string."""
    if base == quote:
        return "1"
    row = db.scalar(select(FxRate).where(FxRate.day == day, FxRate.base == base, FxRate.quote == quote))
    if row is not None:
        return row.rate
    try:
        r = httpx.get(f"{config.settings().fx_url}/{day.isoformat()}", params={"from": base, "to": quote}, timeout=5)
        r.raise_for_status()
        value = str(Decimal(str(r.json()["rates"][quote])))
    except (httpx.HTTPError, KeyError, ValueError, InvalidOperation) as e:
        log.warning("exchange rate unavailable for %s/%s: %s", base, quote, type(e).__name__)
        raise RateUnavailable from e
    db.add(FxRate(day=day, base=base, quote=quote, rate=value))
    db.flush()
    return value


def clean_rate(value: str | float) -> str:
    """A rate typed by the person, checked."""
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("Enter the rate as a number.")
    if not (Decimal("0.000001") <= d <= Decimal("1000000")):
        raise ValueError("That rate looks wrong.")
    return str(d)
