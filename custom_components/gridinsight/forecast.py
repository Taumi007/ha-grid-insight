"""Prognose des Einspeiseerlöses bis Jahresende.

Die noch erwartete Einspeisung wird aus dem Vorjahr übernommen (gleicher
Zeitraum: morgen bis 31.12.).  PV-Erträge sind stark saisonal, deshalb ist
das genauer als eine lineare Hochrechnung.  Fehlt das Vorjahr, wird der
bisherige Tagesschnitt des laufenden Jahres hochgerechnet.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, timedelta


def _shift_year(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29.02.
        return day.replace(year=day.year + years, day=28)


def remaining_kwh(
    today: date,
    daily: Iterable[tuple[date, float]],
    year_kwh: float,
) -> tuple[dict[int, float], str, str]:
    """Erwartete Einspeisung je Monat für den Rest des Jahres (ab morgen).

    `daily`: Tageswerte (Datum, kWh) aus der Statistik, mindestens das Vorjahr.
    Ergebnis: ({Monat: kWh}, Methode, Beschreibung).
    """
    start = today + timedelta(days=1)
    end = date(today.year, 12, 31)
    if start > end:
        return {}, "keine", "Jahr ist abgeschlossen"

    last_start, last_end = _shift_year(start, -1), date(today.year - 1, 12, 31)
    days = sorted(daily)
    first = days[0][0] if days else None
    if first is not None and first <= last_start:
        months: dict[int, float] = {}
        for day, kwh in days:
            if last_start <= day <= last_end:
                months[day.month] = months.get(day.month, 0.0) + kwh
        return months, "vorjahr", f"Einspeisung {last_start:%d.%m.}–31.12.{today.year - 1}"

    elapsed = (today - date(today.year, 1, 1)).days + 1
    if elapsed < 14 or year_kwh <= 0:
        return {}, "zu_wenig_daten", "Zu wenig Daten für eine Prognose"
    per_day = year_kwh / elapsed
    months = {}
    day = start
    while day <= end:
        months[day.month] = months.get(day.month, 0.0) + per_day
        day += timedelta(days=1)
    return months, "linear", f"Tagesschnitt {today.year} ({per_day:.1f} kWh/Tag)"


def revenue_forecast(
    today: date,
    months: dict[int, float],
    year_kwh: float,
    price_for: Callable[[date, float], tuple[float, bool]],
) -> dict[str, float | bool]:
    """Erlös für die erwarteten Mengen.

    `price_for(Tag, bisher eingespeiste kWh im Jahr)` liefert (ct/kWh, geschätzt);
    so greifen Vertragswechsel und Mengenstaffeln im Rest des Jahres.
    """
    total_kwh = 0.0
    revenue = 0.0
    estimated = False
    cumulative = year_kwh
    for month in sorted(months):
        kwh = months[month]
        day = max(date(today.year, month, 15), today + timedelta(days=1))
        ct, est = price_for(day, cumulative)
        revenue += kwh * ct / 100
        estimated = estimated or est
        cumulative += kwh
        total_kwh += kwh
    return {"kwh": total_kwh, "eur": revenue, "geschaetzt": estimated}
