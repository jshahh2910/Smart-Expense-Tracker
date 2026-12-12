"""Forecast rules, checked against a fixed 'today' so results never depend on the date."""

from pathlib import Path
import sys

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import predictor  # noqa: E402

TODAY = pd.Timestamp("2026-12-12")


def frame(rows):
    """rows: (amount, 'YYYY-MM-DD')"""
    return pd.DataFrame({"amount": [a for a, _ in rows], "date": [pd.Timestamp(d) for _, d in rows]})


def steady_history(per_month=1000.0, months=6, end="2026-11"):
    """One expense of `per_month` on the 15th of each of the `months` months up to `end`."""
    periods = pd.period_range(end=pd.Period(end, "M"), periods=months, freq="M")
    return [(per_month, f"{p}-15") for p in periods]


def test_month_end_is_spent_so_far_plus_usual_pace():
    df = frame(steady_history(1000) + [(400, "2026-12-03")])
    p = predictor.predict_monthly_expense(df, TODAY)
    # 19 of 31 days left at a typical ₹1,000/month
    assert p["total_spent"] == 400
    assert p["predicted_total"] == pytest.approx(400 + 1000 * 19 / 31)


def test_one_big_purchase_is_not_multiplied_across_the_month():
    df = frame(steady_history(1000) + [(5000, "2026-12-04")])
    p = predictor.predict_monthly_expense(df, TODAY)
    # Old model: 5000 / 12 days * 31 = ₹12,917. New: the ₹5,000 counts once.
    assert p["predicted_total"] == pytest.approx(5000 + 1000 * 19 / 31)


def test_projection_uses_today_not_the_last_expense_date():
    df = frame(steady_history(1000) + [(600, "2026-12-02")])
    p = predictor.predict_monthly_expense(df, TODAY)
    assert p["days_elapsed"] == 12 and p["days_left"] == 19


def test_one_spike_month_does_not_swing_the_typical_month():
    history = steady_history(1000)
    history[2] = (12000, history[2][1])  # one huge month
    assert predictor.typical_month(frame(history), TODAY) == 1000


def test_unlogged_months_are_skipped_not_counted_as_zero():
    df = frame([(900, "2025-09-10"), (1100, "2025-10-10"), (1000, "2026-11-10")])  # big gap in between
    assert predictor.typical_month(df, TODAY) == 1000


def test_next_month_counts_this_month_as_projected_not_partial():
    df = frame(steady_history(1000) + [(100, "2026-12-01")])
    nxt = predictor.predict_next_month(df, TODAY)
    current = predictor.predict_monthly_expense(df, TODAY)["predicted_total"]
    assert nxt["month"] == pd.Period("2027-01", "M")
    assert nxt["recent_months"][pd.Period("2026-12", "M")] == pytest.approx(current)
    assert nxt["prediction"] == pytest.approx(1000)  # median of five ₹1,000 months and the projection


def test_first_month_ever_extends_its_own_pace():
    df = frame([(600, "2026-12-03"), (600, "2026-12-10")])
    p = predictor.predict_monthly_expense(df, TODAY)
    assert p["method"] == "pace"
    assert p["predicted_total"] == pytest.approx(1200 / 12 * 31)


def test_no_data_gives_no_forecast():
    empty = frame([])
    assert predictor.predict_monthly_expense(empty, TODAY) is None
    assert predictor.predict_next_month(empty, TODAY) is None


def test_nothing_this_month_still_forecasts_from_history():
    df = frame(steady_history(1000))
    assert predictor.predict_monthly_expense(df, TODAY)["predicted_total"] == pytest.approx(1000 * 19 / 31)
    assert predictor.predict_next_month(df, TODAY)["prediction"] == pytest.approx(1000)
