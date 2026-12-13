"""Eigene Preisänderungen ab Stichtag (ohne Home Assistant)."""

import sys
from datetime import date, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "gridinsight"))

from prices import PriceError, apply, normalize  # noqa: E402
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
