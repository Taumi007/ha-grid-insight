"""Eigene Tarife und Preisänderungen ab Stichtag (ohne Home Assistant)."""

import sys
from datetime import date, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "gridinsight"))

from prices import PriceError, apply, normalize, normalize_tariff  # noqa: E402
from tariff import TZ, Contract, CustomerSettings, TariffDB, feed_in_price, supply_price  # noqa: E402

DT = CustomerSettings(grid_tariff="et")
SUPPLY = [Contract(date(2025, 11, 1), "strom_tagnacht", True)]
FEED = [Contract(date(2025, 11, 1), "pv_oeko_plus")]


@pytest.fixture(scope="module")
def db():
    return TariffDB.load()


def at(y, m, d, hour=10):
    return datetime(y, m, d, hour, tzinfo=TZ)


def test_normalize_validates(db):
    with pytest.raises(PriceError):
        normalize({"art": "supply", "product": "strom_tagnacht", "from": "2027-04-01"}, db)  # kein Preis
    with pytest.raises(PriceError):
        normalize({"art": "supply", "product": "strom_dynamisch", "from": "2027-04-01", "energy": "1"}, db)
    with pytest.raises(PriceError):
        normalize({"art": "supply", "product": "strom_einfach", "from": "2027-04-01", "energy_night": "15"}, db)
    with pytest.raises(PriceError):
        normalize({"art": "supply", "product": "strom_tagnacht", "from": "2027-04-01", "rabatt": "-1", "rabatt_until": "2027-01-01"}, db)
    e = normalize({"art": "supply", "product": "strom_tagnacht", "from": "2027-04-01", "energy": "18,5", "rabatt": "−2"}, db)
    assert e["energy"] == 18.5 and e["rabatt"] == -2 and e["id"]


def test_new_prices_from_date(db):
    entry = normalize({"art": "supply", "product": "strom_tagnacht", "from": "2027-04-01", "energy": "18,50", "energy_night": "16"}, db)
    new = TariffDB(apply(db.data, [entry]))
    # bis zum Stichtag unverändert (17,90 − 8,00 Sonderrabatt; Öko+ ist eigener Bestandteil)
    before = supply_price(new, at(2027, 3, 31), SUPPLY, DT)
    assert before.energy == pytest.approx(supply_price(db, at(2027, 3, 31), SUPPLY, DT).energy)
    # ab Stichtag neuer Preis; der bis 31.3.2027 befristete Rabatt läuft aus, Grundpreis übernommen
    after = supply_price(new, at(2027, 4, 1), SUPPLY, DT)
    assert after.energy == pytest.approx(18.50)
    night = supply_price(new, at(2027, 4, 1, 2), SUPPLY, DT)
    assert night.energy == pytest.approx(16.00)
    v = new.version_at(new.supply_products()["strom_tagnacht"]["versions"], date(2027, 4, 1))
    assert v["base_fee_year"] == 21.0 and v["user"]


def test_new_discount(db):
    entry = normalize({"art": "supply", "product": "strom_tagnacht", "from": "2027-04-01", "rabatt": "-5", "rabatt_night": "-4", "rabatt_until": "2028-03-31"}, db)
    new = TariffDB(apply(db.data, [entry]))
    assert supply_price(new, at(2027, 6, 1), SUPPLY, DT).energy == pytest.approx(17.90 - 5)
    assert supply_price(new, at(2028, 4, 1), SUPPLY, DT).energy == pytest.approx(17.90)


def test_feed_in_new_price(db):
    entry = normalize({"art": "feed_in", "product": "pv_oeko_plus", "from": "2026-12-01", "energy": "5"}, db)
    new = TariffDB(apply(db.data, [entry]))
    assert feed_in_price(new, at(2026, 12, 2), FEED, SUPPLY).price == pytest.approx(5.0)
    assert feed_in_price(new, at(2026, 11, 2), FEED, SUPPLY, year_kwh=100).price == pytest.approx(9.0)


class FixedSpot:
    def spot(self, when):
        return 10.0

    def index(self, kind, product, month):
        return None


def test_user_tariff_validation():
    ok = {"art": "supply", "typ": "fixed", "name": "Anbieter X", "energy": "15,9", "base_fee_year": "48"}
    for bad, msg in (
        ({**ok, "name": " "}, "Name"),
        ({**ok, "typ": "monthly_index"}, "Preismodell"),
        ({**ok, "energy": ""}, "Arbeitspreis"),
        ({**ok, "typ": "tagnacht"}, "Nachtstrom"),
        ({**ok, "rabatt_until": "2027-01-01"}, "ohne Rabatt"),
        ({**ok, "art": "feed_in", "typ": "tagnacht"}, "Preismodell"),
    ):
        with pytest.raises(PriceError, match=msg):
            normalize_tariff(bad, [])
    t = normalize_tariff(ok, [])
    assert t["id"].startswith("eigen_") and t["from"] == "2000-01-01" and t["energy"] == 15.9
    with pytest.raises(PriceError, match="Namen"):
        normalize_tariff({**ok, "name": "anbieter x"}, [t])
    with pytest.raises(PriceError, match="Art"):
        normalize_tariff({**ok, "id": t["id"], "art": "feed_in"}, [t])
    again = normalize_tariff({**ok, "id": t["id"], "energy": "16"}, [t])   # bearbeiten: gleiche id
    assert again["id"] == t["id"] and again["energy"] == 16


def test_user_tariffs_calculate(db):
    tariffs = [
        normalize_tariff({"art": "supply", "typ": "tagnacht", "name": "TagNacht X", "energy": "20", "energy_night": "14",
                          "base_fee_year": "30", "rabatt": "-2", "rabatt_until": "2026-12-31"}, []),
        normalize_tariff({"art": "supply", "typ": "spot", "name": "Dyn X", "markup": "1,5", "from": "2024-01-01"}, []),
        normalize_tariff({"art": "feed_in", "typ": "spot", "name": "PV dyn X", "markup": "0,8"}, []),
        normalize_tariff({"art": "feed_in", "typ": "fixed", "name": "PV fix X", "energy": "8,5"}, []),
    ]
    tn, dyn, pvdyn, pvfix = tariffs
    new = TariffDB(apply(db.data, [], tariffs))
    assert new.supply_products()[tn["id"]]["user"] is True and tn["id"] not in db.supply_products()
    day = supply_price(new, at(2026, 6, 1, 10), [Contract(date(2020, 1, 1), tn["id"])], DT)
    night = supply_price(new, at(2026, 6, 1, 2), [Contract(date(2020, 1, 1), tn["id"])], DT)
    assert day.energy == pytest.approx(18) and night.energy == pytest.approx(12)
    later = supply_price(new, at(2027, 2, 1, 10), [Contract(date(2020, 1, 1), tn["id"])], DT)
    assert later.energy == pytest.approx(20)       # Rabatt abgelaufen
    spot = supply_price(new, at(2026, 6, 1, 10), [Contract(date(2024, 1, 1), dyn["id"])], DT, FixedSpot())
    assert spot.energy == pytest.approx(11.5)
    assert feed_in_price(new, at(2026, 6, 1), [Contract(date(2026, 1, 1), pvdyn["id"])], [], FixedSpot()).price == pytest.approx(9.2)
    assert feed_in_price(new, at(2026, 6, 1), [Contract(date(2026, 1, 1), pvfix["id"])], []).price == pytest.approx(8.5)
    # Preisänderung auf eigenen Tarif
    change = normalize({"art": "supply", "product": tn["id"], "from": "2027-04-01", "energy": "22"}, new)
    newer = TariffDB(apply(db.data, [change], tariffs))
    assert supply_price(newer, at(2027, 5, 1, 10), [Contract(date(2020, 1, 1), tn["id"])], DT).energy == pytest.approx(22)
