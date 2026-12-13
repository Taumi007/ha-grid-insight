"""Engine-Tests gegen veröffentlichte VKW-Werte (Stand 12/2026)."""

import sys
from datetime import date, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "gridinsight"))

from market import parse_flex_index, parse_pv_flex_tariffs  # noqa: E402
from tariff import (  # noqa: E402
    TZ,
    Contract,
    CustomerSettings,
    MarketData,
    PriceUnavailable,
    TariffDB,
    calculate_period,
    feed_in_price,
    feed_in_split,
    fixed_costs,
    supply_price,
)

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def db():
    return TariffDB.load()


S = CustomerSettings()


def t(*args):
    return datetime(*args, tzinfo=TZ)


def test_duo_oeko_matches_vkw_rechner(db):
    """vkw.at Preisrechner (API) für Strom Duo Öko+, 3.500 kWh:
    totalConsumptionPriceHt 19,41 / Nt 17,02 ct, totalBasePrice 158,42 €."""
    c = [Contract(date(2026, 4, 1), "strom_duo", True)]
    normal = supply_price(db, t(2026, 12, 13, 12), c, S)
    summer = supply_price(db, t(2026, 7, 1, 12), c, S)
    assert round(normal.gross(normal.total), 2) == 19.41
    assert round(summer.gross(summer.total), 2) == 17.02
    assert round(fixed_costs(db, date(2026, 12, 1), c, S).total_gross, 2) == 158.42


def test_duo_energy_prices(db):
    c = [Contract(date(2026, 4, 1), "strom_duo")]
    p = supply_price(db, t(2026, 8, 3, 15, 59), c, S)
    assert p.energy_band == "sommertarif" and round(p.gross(p.energy), 2) == 10.08
    p = supply_price(db, t(2026, 8, 3, 16, 0), c, S)
    assert p.energy_band == "normal" and round(p.gross(p.energy), 2) == 11.28
    # Sonderrabatt endet 31.03.2027
    p = supply_price(db, t(2027, 4, 1, 9), c, S)
    assert round(p.gross(p.energy), 2) == 14.64
    # ohne 1/4-h-Werte kein Sommertarif
    p = supply_price(db, t(2026, 8, 3, 12), c, CustomerSettings(smart_meter_15min=False))
    assert p.energy_band == "normal" and p.grid_band == "normal"


def test_flex_example_april_2025(db):
    """Produktblatt: April 2025 -> 12,12 ct/kWh brutto (Aufschlag 1,20)."""
    c = [Contract(date(2025, 1, 1), "strom_flex")]
    p = supply_price(db, t(2025, 4, 10, 8), c, S)
    assert round(p.gross(p.energy), 2) == 12.12


def test_flex_new_markup_formula(db):
    """vkw.at/strom-flex Dez 2026: 24,8530 -> 34,2936 ct brutto (Aufschlag 1,24)."""
    c = [Contract(date(2027, 6, 1), "strom_flex")]

    class M:
        def spot(self, when):
            return None

        def index(self, kind, product, month):
            return 24.853

    p = supply_price(db, t(2027, 7, 1, 8), c, S, M())
    assert abs(p.gross(p.energy) - 34.2936) < 0.001  # vkw rundet intern


def test_flex_published_october_2026(db):
    """vkw.at/strom-flex Okt 2026: 18,1883 -> 25,4484 ct brutto (Aufschlag 1,20)."""
    c = [Contract(date(2026, 4, 1), "strom_flex")]
    p = supply_price(db, t(2026, 10, 15, 8), c, S)
    assert abs(p.gross(p.energy) - 25.4484) < 0.001


def test_flex_missing_index(db):
    c = [Contract(date(2026, 1, 1), "strom_flex")]
    with pytest.raises(PriceUnavailable):
        supply_price(db, t(2026, 2, 1, 8), c, S)
    p = supply_price(db, t(2026, 2, 1, 8), c, S, allow_missing_energy=True)
    assert p.energy_missing and p.grid_energy == 4.96


def test_dynamic(db):
    c = [Contract(date(2026, 1, 1), "strom_dynamisch", True)]

    class M:
        def spot(self, when):
            return 10.235  # 102,35 €/MWh

        def index(self, *a):
            return None

    p = supply_price(db, t(2026, 11, 1, 18), c, S, M())
    assert round(p.energy, 3) == 11.475
    assert round(p.oeko * 1.2, 2) == 0.84


def test_grid_2025_double_tariff(db):
    c = [Contract(date(2025, 1, 1), "strom_flex")]
    dt = CustomerSettings(grid_tariff="dt")
    day = supply_price(db, t(2025, 5, 5, 12), c, dt, allow_missing_energy=True)
    night = supply_price(db, t(2025, 5, 5, 23), c, dt, allow_missing_energy=True)
    assert (day.grid_energy, night.grid_energy) == (5.50, 4.43)
    assert day.electricity_tax == 1.5
    # Doppeltarif endet 31.3.2026 -> danach Eintarif/SNAP
    after = supply_price(db, t(2026, 4, 2, 23), c, dt, allow_missing_energy=True)
    assert after.grid_band == "normal" and after.grid_energy == 4.96


def test_pv_flex(db):
    fc = [Contract(date(2026, 1, 1), "pv_flex")]
    p = feed_in_price(db, t(2026, 11, 15, 12), fc, [])
    assert round(p.price, 2) == 24.63 and not p.estimated
    p = feed_in_price(db, t(2026, 12, 15, 12), fc, [])
    assert p.estimated and p.index_month == "2026-11"


def test_pv_oeko_condition(db):
    fc = [Contract(date(2020, 1, 1), "pv_oeko_plus")]
    p = feed_in_price(db, t(2026, 6, 1, 12), fc, [Contract(date(2020, 1, 1), "strom_duo", False)])
    assert not p.condition_ok
    p = feed_in_price(db, t(2026, 6, 1, 12), fc, [Contract(date(2020, 1, 1), "strom_duo", True)])
    assert p.condition_ok


def test_contract_switch_on_stichtag(db):
    c = [Contract(date(2026, 4, 1), "strom_duo"), Contract(date(2026, 10, 1), "strom_flex", True)]
    assert supply_price(db, t(2026, 9, 30, 23, 59), c, S).product == "strom_duo"
    p = supply_price(db, t(2026, 10, 1, 0, 0), c, S)
    assert p.product == "strom_flex" and p.oeko > 0


def test_invoice_year(db):
    c = [Contract(date(2026, 4, 1), "strom_duo", True)]
    imports = [(t(2026, 7, 1, 12), 100.0), (t(2026, 7, 1, 20), 200.0)]
    inv = calculate_period(db, t(2026, 7, 1), t(2026, 8, 1), imports, c, S)
    assert inv.import_kwh == 300
    expected_var = 100 * (8.40 + 0.70 + 3.97 + 0.393 + 0.62 + 0.1) / 100 + 200 * (9.40 + 0.70 + 4.96 + 0.393 + 0.62 + 0.1) / 100
    expected_fix = (36 + 54 + 3.796 + 19.02 + 19.2) * 31 / 365
    assert sum(l.net for l in inv.lines) == pytest.approx(expected_var + expected_fix)
    assert inv.net == pytest.approx(expected_var + expected_fix, abs=0.05)


def test_parse_flex_page():
    values = parse_flex_index((FIX / "strom-flex.html").read_text(encoding="utf-8"))
    assert values["2026-12"] == 24.853 and values["2026-07"] == 10.2846


def test_parse_pv_flex_page():
    values = parse_pv_flex_tariffs((FIX / "pv-einspeisetarif-flex.html").read_text(encoding="utf-8"))
    assert values["2025-12"] == 10.66 and values["2026-11"] == 24.63 and len(values) == 12


def test_real_invoice_june_2026_tagnacht(db):
    """Reale vkw/Vorarlberg-Netz-Rechnung Juni 2026, Strom TagNacht Öko+,
    565 kWh, davon ~33,3 kWh im Sommer-Niedertarif (SNAP, 10–16 Uhr).
    Rechnung: Energie 61,63 / Netz 35,93 / Abgaben 5,94 / netto 103,50 /
    USt 8,37 (von 41,87) + 12,33 (von 61,63) / brutto 124,20."""
    c = [Contract(date(2026, 4, 1), "strom_tagnacht", True)]
    imports = []
    for day in range(1, 31):
        imports.append((t(2026, 6, day, 12), 33.3 / 30))
        imports.append((t(2026, 6, day, 20), 531.7 / 30))
    inv = calculate_period(db, t(2026, 6, 1), t(2026, 7, 1), imports, c, S)
    assert inv.groups == {"Energie": 61.63, "Netz": 35.93, "Abgaben": 5.94}
    assert inv.vat_bases == {"Energie": 61.63, "Netz": 41.87}
    assert inv.net == 103.50
    assert inv.vat == 20.70
    assert inv.gross == 124.20


# Reale Gutschriften PV-Einspeisetarif Öko+ 2026 (kWh, Gutschrift €, Jahresmenge davor)
OEKO_PV_2026 = [
    (1, 79, 7.11, 0),
    (2, 155, 13.95, 79),
    (3, 419, 37.71, 234),
    (7, 640, 57.60, 2706),     # Apr–Jun ~2.110 kWh geschätzt aus HA-Zähler
    (8, 454, 34.66, 3356),     # 144 kWh Stufe 1 + 310 kWh Stufe 2
    (9, 680, 47.60, 3810),
    (10, 313, 21.91, 4490),
    (11, 15, 1.05, 4803),
]


@pytest.mark.parametrize(("month", "kwh", "credit", "before"), OEKO_PV_2026)
def test_real_feed_in_credit_oeko_plus(db, month, kwh, credit, before):
    supply = [Contract(date(2026, 4, 1), "strom_tagnacht", True)]
    feed = [Contract(date(2020, 1, 1), "pv_oeko_plus")]
    start = t(2026, month, 1)
    end = t(2026, month + 1, 1)
    inv = calculate_period(
        db, start, end, [], supply, S, exports=[(t(2026, month, 10, 12), kwh)], feed_in_contracts=feed,
        export_year_kwh=before,
    )
    assert inv.feed_in_net == pytest.approx(credit)


def test_feed_in_tier_split_august(db):
    supply = [Contract(date(2026, 4, 1), "strom_tagnacht", True)]
    feed = [Contract(date(2020, 1, 1), "pv_oeko_plus")]
    parts = feed_in_split(db, t(2026, 8, 10, 12), feed, supply, None, 454, 3356)
    assert [(fp.tier, fp.price, round(k, 3)) for fp, k in parts] == [(1, 9.0, 144), (2, 7.0, 310)]
    # neues Jahr -> wieder Stufe 1
    assert feed_in_price(db, t(2026, 1, 1, 12), feed, supply, None, 0).tier == 1


def test_feed_in_2025_with_bonus(db):
    supply = [Contract(date(2025, 1, 1), "strom_tagnacht", True)]
    feed = [Contract(date(2025, 1, 1), "pv_standard"), Contract(date(2025, 11, 1), "pv_oeko_plus")]
    # Gutschrift Okt 2025 – Jan 2026: 328 Standard, 82 + 25 Öko+ Stufe 2, 79 kWh Jan 2026 Stufe 1
    inv = calculate_period(
        db, t(2025, 10, 1), t(2026, 2, 1), [], supply, S,
        exports=[(t(2025, 10, 10), 328), (t(2025, 11, 10), 82), (t(2025, 12, 10), 25), (t(2026, 1, 10), 79)],
        feed_in_contracts=feed, export_year_kwh=5000,
    )
    assert inv.feed_in_net == pytest.approx(41.91)


def test_feed_in_switch_2027_2028(db):
    feed = [
        Contract(date(2020, 1, 1), "pv_oeko_plus"),
        Contract(date(2027, 1, 1), "pv_flex_fixpreis_2027"),
        Contract(date(2028, 1, 1), "pv_flex"),
    ]
    supply = [Contract(date(2026, 4, 1), "strom_tagnacht", True)]
    assert feed_in_price(db, t(2027, 6, 1, 12), feed, supply).price == 7.00
    assert feed_in_price(db, t(2028, 2, 1, 12), feed, supply).product == "pv_flex"
