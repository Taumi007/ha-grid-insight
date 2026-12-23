"""Prognose des Einspeiseerlöses."""

from datetime import date, timedelta

from custom_components.gridinsight.forecast import remaining_kwh, revenue_forecast


def _days(start: date, end: date, kwh: float):
    out, day = [], start
    while day <= end:
        out.append((day, kwh))
        day += timedelta(days=1)
    return out


def test_previous_year_profile():
    daily = _days(date(2025, 1, 1), date(2025, 12, 31), 2.0)
    months, method, _ = remaining_kwh(date(2026, 11, 30), daily, 1000.0)
    assert method == "vorjahr"
    assert months == {12: 62.0}
    months, _, _ = remaining_kwh(date(2026, 12, 23), daily, 1000.0)
    assert months == {12: 16.0}      # 24.–31.12.


def test_linear_fallback_and_end_of_year():
    months, method, _ = remaining_kwh(date(2026, 12, 21), [], 3550.0)   # 355 Tage
    assert method == "linear"
    assert round(sum(months.values()), 6) == 100.0
    assert remaining_kwh(date(2026, 1, 5), [], 10.0)[1] == "zu_wenig_daten"
    assert remaining_kwh(date(2026, 12, 31), [], 10.0)[0] == {}


def test_revenue_uses_tiers_and_contract_change():
    seen = []

    def price_for(day, kwh_before):
        seen.append((day, kwh_before))
        return (7.0 if kwh_before < 1100 else 5.0), False

    res = revenue_forecast(date(2026, 10, 20), {10: 50.0, 11: 100.0, 12: 30.0}, 1000.0, price_for)
    assert seen[0] == (date(2026, 10, 21), 1000.0)
    assert seen[2] == (date(2026, 12, 15), 1150.0)
    assert res["kwh"] == 180.0
    assert round(res["eur"], 2) == round((50 + 100) * 0.07 + 30 * 0.05, 2)
