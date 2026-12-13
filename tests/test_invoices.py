"""Erfasste Rechnungen nachrechnen (ohne Home Assistant)."""

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "gridinsight"))

from invoices import InvoiceError, compare_invoice, normalize, scaled_rows  # noqa: E402
from tariff import TZ, Contract, CustomerSettings, TariffDB  # noqa: E402

DT = CustomerSettings(grid_tariff="dt")
SUPPLY = [Contract(date(2021, 3, 20), "mbs_tagnacht"), Contract(date(2025, 11, 1), "strom_tagnacht", True)]
FEED = [Contract(date(2023, 7, 25), "pv_standard"), Contract(date(2025, 11, 1), "pv_oeko_plus")]


@pytest.fixture(scope="module")
def db():
    return TariffDB.load()


def hourly(start, end, kwh_per_hour):
    out, t = [], datetime.combine(start, datetime.min.time(), TZ)
    stop = datetime.combine(end + timedelta(days=1), datetime.min.time(), TZ)
    while t < stop:
        out.append((t, kwh_per_hour))
        t += timedelta(hours=1)
    return out


def test_normalize_validates():
    inv = normalize({"von": "2024-12-01", "bis": "2024-12-31", "brutto": "220,55", "kwh_tag": 825, "kwh_nacht": "575",
                     "gruppen": {"energie": "149,01", "zuschuss": "-43,59"}, "bezeichnung": "  mbs   Dezember "})
    assert inv["kwh"] == 1400 and inv["brutto"] == 220.55 and inv["bezeichnung"] == "mbs Dezember"
    assert inv["gruppen"] == {"energie": 149.01, "zuschuss": -43.59} and len(inv["id"]) == 32
    for bad, msg in (
        ({"von": "2024-12-31", "bis": "2024-12-01", "brutto": 1}, "Ende"),
        ({"von": "2024-12-01", "bis": "2024-12-31"}, "brutto"),
        ({"von": "2024-12-01", "bis": "2024-12-31", "brutto": 1, "kwh_tag": 5}, "beide"),
        ({"von": "2024-12-01", "bis": "2024-12-31", "brutto": 1, "kwh": -3}, "negativ"),
        ({"von": "2024-12-01", "bis": "2024-12-31", "brutto": 1, "kwh": 10, "kwh_tag": 1, "kwh_nacht": 2}, "Summe"),
        ({"von": "x", "bis": "2024-12-31", "brutto": 1}, "Datum"),
    ):
        with pytest.raises(InvoiceError, match=msg):
            normalize(bad)


def test_bill_without_meter_data_matches(db):
    """Keine Zählerdaten: Mengen der Rechnung werden auf die Zählwerk-Stunden
    verteilt -> mbs Dezember 2024 auf den Cent (brutto 220,55)."""
    inv = normalize({"von": "2024-12-01", "bis": "2024-12-31", "brutto": 220.55, "kwh_tag": 825, "kwh_nacht": 575})
    res = compare_invoice(db, inv, [], [], SUPPLY, FEED, DT)
    assert res["zaehler"] is None
    assert res["mengen"]["brutto"] == 220.55 and res["mengen"]["abweichung"] == 0
    assert res["mengen"]["gruppen"] == {"energie": 149.01, "netz": 69.71, "abgaben": 1.40, "zuschuss": -43.59}
    assert "Keine Zählerdaten für diesen Zeitraum" in res["hinweise"]


def test_bill_with_meter_data(db):
    """Zähler misst 2 % mehr: Abweichung nur beim Zähler-Vergleich."""
    start, end = date(2026, 6, 1), date(2026, 6, 30)
    meter = hourly(start, end, 565 * 1.02 / 720)
    inv = normalize({"von": "2026-06-01", "bis": "2026-06-30", "brutto": 124.20, "kwh": 565, "bezeichnung": "vkw Juni"})
    res = compare_invoice(db, inv, meter, [], SUPPLY, FEED, CustomerSettings(grid_tariff="dt"))
    assert res["gemessen_kwh"] == pytest.approx(576.3, abs=0.1)
    assert res["zaehler"]["kwh"] == pytest.approx(576.3, abs=0.1)
    assert res["mengen"]["kwh"] == pytest.approx(565)
    # 11,3 kWh mehr gemessen -> rund 2,30 € höher als mit Rechnungsmengen
    assert res["mengen"]["brutto"] - res["zaehler"]["brutto"] == pytest.approx(-2.3, abs=0.3)
    assert abs(res["mengen"]["abweichung"]) < 2


def test_scaled_rows_day_night(db):
    start = datetime(2025, 12, 1, tzinfo=TZ)
    end = datetime(2026, 1, 1, tzinfo=TZ)
    rows = scaled_rows(db, hourly(date(2025, 12, 1), date(2025, 12, 31), 1.0), start, end, None, 791, 610)
    day = sum(k for t, k in rows if db.window_active("tagstrom_ht", t))
    assert day == pytest.approx(791) and sum(k for _, k in rows) == pytest.approx(1401)


def test_feed_in_credit(db):
    """Gutschrift PV Standard 2024: 7 ct + 6 ct Sonderbonus."""
    inv = normalize({"art": "einspeisung", "von": "2024-04-01", "bis": "2024-08-31", "brutto": 389.22, "kwh": 2994})
    res = compare_invoice(db, inv, [], [], SUPPLY, FEED, DT)
    assert res["mengen"]["brutto"] == pytest.approx(389.22)
    assert res["mengen"]["abweichung"] == pytest.approx(0)


def test_meter_fee_invoice(db):
    drehstrom = CustomerSettings(grid_tariff="dt", feed_in_meter="drehstrom")
    inv = normalize({"art": "messentgelt", "von": "2024-03-01", "bis": "2024-03-31", "brutto": "1,92", "kwh": 5})
    assert inv["kwh"] is None and inv["gruppen"] == {}
    res = compare_invoice(db, inv, [], [], SUPPLY, FEED, drehstrom)
    assert res["mengen"]["netto"] == pytest.approx(1.60 * 12 * 31 / 365, abs=0.01)
    assert res["mengen"]["brutto"] == pytest.approx(res["mengen"]["netto"] * 1.2, abs=0.01)
    assert res["zaehler"] is None and res["hinweise"] == []
    # nur ab Beginn des Einspeisevertrags (25.7.2023)
    first = compare_invoice(db, normalize({"art": "messentgelt", "von": "2023-07-01", "bis": "2023-07-31", "brutto": 0.47}),
                            [], [], SUPPLY, FEED, drehstrom)
    assert first["mengen"]["positionen"][0]["menge"] == 7
    # ohne eigenen Einspeisezähler in den Einstellungen: Hinweis
    none = compare_invoice(db, inv, [], [], SUPPLY, FEED, DT)
    assert none["mengen"]["brutto"] == 0 and "Einspeisezähler" in none["hinweise"][0]
