"""WebSocket-API des Panels mit synthetischer Langzeitstatistik.

Mit GI_WRITE_HARNESS=1 werden die Antworten als Testdaten für
tests/harness/index.html geschrieben (Browser-Vorschau des Panels).
"""

import json
import math
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util

from custom_components.gridinsight.const import DOMAIN

TZ = dt_util.get_time_zone("Europe/Vienna")
HARNESS = Path(__file__).parents[1] / "harness"


def _import_kwh(t: datetime) -> float:
    base = 0.45 + 0.35 * math.sin((t.hour - 6) / 24 * 2 * math.pi) ** 2
    winter = 1.0 + 0.6 * math.cos((t.timetuple().tm_yday - 15) / 365 * 2 * math.pi)
    evening = 0.6 if 17 <= t.hour <= 21 else 0.0
    return round((base + evening) * winter, 3)


def _export_kwh(t: datetime) -> float:
    season = max(0.0, math.sin((t.timetuple().tm_yday - 80) / 365 * 2 * math.pi) * 0.5 + 0.55)
    sun = max(0.0, math.sin((t.hour - 6) / 14 * math.pi)) if 6 <= t.hour <= 20 else 0.0
    return round(3.2 * season * sun, 3)


async def fake_stats(hass, entities, start, end, period="hour"):
    step = {"hour": timedelta(hours=1), "5minute": timedelta(minutes=5), "day": timedelta(days=1)}[period]
    scale = step / timedelta(hours=1)
    rows = {k: [] for k in entities}
    # Zählerdaten erst ab 1.7.2023, Lücke im März 2025 (wie bei echten Installationen)
    t = max(start.astimezone(TZ), datetime(2023, 7, 1, tzinfo=TZ))
    while t < end:
        if datetime(2025, 3, 5, tzinfo=TZ) <= t < datetime(2025, 3, 25, tzinfo=TZ):
            t = (t.astimezone(dt_util.UTC) + step).astimezone(TZ)
            continue
        if "import" in rows:
            rows["import"].append((t, _import_kwh(t) * scale if period != "day" else sum(_import_kwh(t + timedelta(hours=i)) for i in range(24))))
        if "export" in rows:
            rows["export"].append((t, _export_kwh(t) * scale if period != "day" else sum(_export_kwh(t + timedelta(hours=i)) for i in range(24))))
        t = (t.astimezone(dt_util.UTC) + step).astimezone(TZ)
    return rows, []


async def fake_spot(self, start, end, cache=None):
    prices = {}
    t = datetime.combine(start, datetime.min.time(), TZ).astimezone(dt_util.UTC)
    stop = datetime.combine(end + timedelta(days=1), datetime.min.time(), TZ).astimezone(dt_util.UTC)
    while t < stop:
        local = t.astimezone(TZ)
        dip = -6 * math.exp(-((local.hour + local.minute / 60 - 13) ** 2) / 6) if 3 <= local.month <= 9 else 0
        peak = 5 * math.exp(-((local.hour + local.minute / 60 - 19) ** 2) / 4)
        prices[t] = round(9 + peak + dip + 2 * math.sin(local.timetuple().tm_yday / 9), 3)
        t += timedelta(minutes=15)
    (cache or self.market).add_spot(prices)


async def _setup(hass: HomeAssistant):
    hass.states.async_set("sensor.bezug", "34000.0", {"unit_of_measurement": "kWh", "device_class": "energy", "state_class": "total_increasing"})
    hass.states.async_set("sensor.einspeisung", "16700.0", {"unit_of_measurement": "kWh", "device_class": "energy", "state_class": "total_increasing"})
    hass.states.async_set("sensor.leistung", "640", {"unit_of_measurement": "W", "device_class": "power"})
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    for answer in (
        {"name": "Strom", "import_sensor": "sensor.bezug", "export_sensor": "sensor.einspeisung", "power_sensor": "sensor.leistung", "power_invert": False},
        {"grid": "vorarlberg_ne7", "meter": "drehstrom", "grid_tariff": "et", "smart_meter_15min": True, "feed_in_meter": "none"},
        {"product": "strom_tagnacht", "oeko_plus": True, "from": "2026-04-01"},
        {"product": "pv_oeko_plus", "from": "2020-01-01"},
    ):
        flow = await hass.config_entries.flow.async_configure(flow["flow_id"], answer)
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    entry = flow["result"]
    # Umstieg 2027/2028 wie im echten Setup
    for product, start in (("pv_flex_fixpreis_2027", "2027-01-01"), ("pv_flex", "2028-01-01")):
        res = await hass.config_entries.options.async_init(entry.entry_id)
        res = await hass.config_entries.options.async_configure(res["flow_id"], {"next_step_id": "add_feed_in"})
        await hass.config_entries.options.async_configure(res["flow_id"], {"product": product, "from": start})
        await hass.async_block_till_done()
    return entry


async def test_panel_api(hass: HomeAssistant, hass_ws_client, freezer) -> None:
    client = await hass_ws_client(hass)  # vor dem Zeitsprung: Token-iat
    freezer.move_to(dt_util.as_utc(datetime(2026, 12, 13, 20, 7, tzinfo=TZ)))
    await hass.config.async_set_time_zone("Europe/Vienna")
    with patch("custom_components.gridinsight.coordinator.async_read_statistics", fake_stats), patch(
        "custom_components.gridinsight.websocket.async_read_statistics", fake_stats
    ), patch("custom_components.gridinsight.coordinator.GridInsightCoordinator.fetch_spot", fake_spot), patch(
        "custom_components.gridinsight.coordinator.HISTORY_PAUSE", 0
    ):
        entry = await _setup(hass)
        await hass.async_block_till_done()
        out = {}

        async def call(msg):
            await client.send_json_auto_id(msg)
            res = await client.receive_json()
            assert res["success"], res
            return res["result"]

        out["entries"] = await call({"type": "gridinsight/entries"})
        assert out["entries"]["entries"][0]["entry_id"] == entry.entry_id

        ov = out["overview"] = await call({"type": "gridinsight/overview"})
        assert ov["contract"]["product"] == "strom_tagnacht"
        assert round(ov["price"]["total"], 2) == 20.01
        parts = ov["price"]["parts"]
        assert abs(sum(parts.values()) - ov["price"]["total"]) < 0.001
        assert ov["feed_in"]["tier"] == 2 and ov["feed_in"]["tiers"][0]["up_to"] == 3500
        assert {p["product"] for p in ov["products"]} >= {"strom_duo", "strom_flex", "strom_dynamisch", "strom_tagnacht"}
        assert len(ov["products"][0]["profile"]) == 24
        assert abs(ov["cost_per_hour"] - 0.64 * ov["price"]["total"] / 100) < 1e-4

        curve = out["price_curve"] = await call({"type": "gridinsight/price_curve"})
        assert len(curve["points"]) == 2 * 96
        assert round(curve["points"][0]["total"], 2) == 20.01

        months = out["months"] = await call({"type": "gridinsight/months", "count": 12})
        assert [m["month"] for m in months["months"]][-1] == "2026-12"
        june = next(m for m in months["months"] if m["month"] == "2026-06")
        assert june["costs"]["energie"] > 0 and june["revenue"] > 0
        jan = next(m for m in months["months"] if m["month"] == "2026-01")
        assert jan["warnings"]  # TagNacht erst ab 1.4.2026 hinterlegt

        long = out["months"] = await call({"type": "gridinsight/months", "count": 60})
        assert len(long["months"]) == 60 and long["months"][0]["import_kwh"] == 0  # vor Datenbeginn
        assert next(m for m in long["months"] if m["month"] == "2023-07")["import_kwh"] > 0

        usage = out["consumption"] = await call({"type": "gridinsight/consumption"})
        assert usage["months"][0]["month"] == "2023-07" and usage["has_export"]
        march = next(m for m in usage["months"] if m["month"] == "2025-03")
        assert march["hours"] < 31 * 24 * 0.8 and usage["months"][-1]["partial"]

        cmp = out["compare"] = await call({"type": "gridinsight/compare"})
        assert cmp["von"] == "2026-04-01"
        names = {r["product"]: r for r in cmp["results"]}
        assert names["_current"]["total"] == names["strom_tagnacht"]["total"]
        assert names["strom_dynamisch"]["complete"]
        assert names["strom_flex"]["estimated_eur"] > 0  # Index Apr–Jun 2026 fehlt

        # Rechnungen erfassen, vergleichen, löschen
        await client.send_json_auto_id({"type": "gridinsight/invoice/save", "rechnung": {"von": "2026-06-30", "bis": "2026-06-01", "brutto": 1}})
        res = await client.receive_json()
        assert not res["success"] and "Ende" in res["error"]["message"]
        bills = [
            {"von": "2026-06-01", "bis": "2026-06-30", "brutto": "124,20", "kwh": 565, "bezeichnung": "vkw Juni",
             "gruppen": {"energie": 61.63, "netz": 35.93, "abgaben": 5.94}},
            {"von": "2026-11-01", "bis": "2026-11-30", "brutto": 262.5, "kwh_tag": 760, "kwh_nacht": 600, "bezeichnung": "vkw November"},
            {"art": "einspeisung", "von": "2026-08-01", "bis": "2026-08-31", "brutto": 34.66, "kwh": 454, "bezeichnung": "PV August"},
            {"von": "2025-12-01", "bis": "2025-12-31", "brutto": 288.0, "kwh": 1401, "bezeichnung": "vor Vertragsbeginn"},
        ]
        saved = [(await call({"type": "gridinsight/invoice/save", "rechnung": b}))["rechnung"] for b in bills]
        assert saved[0]["brutto"] == 124.2 and saved[1]["kwh"] == 1360
        inv = await call({"type": "gridinsight/invoices"})
        assert [r["von"] for r in inv["rechnungen"]] == ["2026-11-01", "2026-08-01", "2026-06-01", "2025-12-01"]
        june_bill = next(r for r in inv["rechnungen"] if r["von"] == "2026-06-01")["vergleich"]
        assert june_bill["zaehler"]["brutto"] > 0 and june_bill["mengen"]["kwh"] == 565
        assert abs(june_bill["mengen"]["abweichung"]) < 15
        pv = next(r for r in inv["rechnungen"] if r["art"] == "einspeisung")["vergleich"]
        assert pv["mengen"]["brutto"] > 0
        old = next(r for r in inv["rechnungen"] if r["von"] == "2025-12-01")["vergleich"]
        assert any("Energiepreis" in w or "Liefervertrag" in w for w in old["hinweise"])
        # Zählergebühr Einspeisung: ohne eigenen Einspeisezähler in den Einstellungen 0 € + Hinweis
        await call({"type": "gridinsight/invoice/save", "rechnung": {
            "art": "messentgelt", "von": "2026-10-01", "bis": "2026-10-31", "brutto": "1,92", "kwh": 99, "bezeichnung": "Zähler Oktober"}})
        # gespeichert: nach Neuladen der Integration noch da
        tmp = await call({"type": "gridinsight/invoice/save", "rechnung": {"von": "2026-01-01", "bis": "2026-01-31", "brutto": 1}})
        await call({"type": "gridinsight/invoice/delete", "rechnung_id": tmp["rechnung"]["id"]})
        await client.send_json_auto_id({"type": "gridinsight/invoice/delete", "rechnung_id": tmp["rechnung"]["id"]})
        assert not (await client.receive_json())["success"]
        out["invoices"] = await call({"type": "gridinsight/invoices"})
        assert len(out["invoices"]["rechnungen"]) == 5
        fee = next(r for r in out["invoices"]["rechnungen"] if r["art"] == "messentgelt")
        assert fee["kwh"] is None and fee["tarife"] == [] and fee["vergleich"]["mengen"]["abweichung"] == 1.92
        assert "Einspeisezähler" in fee["vergleich"]["hinweise"][0]
        tarife = {r["von"]: r["tarife"] for r in out["invoices"]["rechnungen"]}
        assert tarife["2026-06-01"] and tarife["2026-08-01"] and tarife["2025-12-01"] == []

        # eigene Preisänderung ab Stichtag
        plist = await call({"type": "gridinsight/prices"})
        assert plist["preise"] == [] and plist["produkte"][0]["in_use"]
        tn = next(p for p in plist["produkte"] if p["product"] == "strom_tagnacht")
        assert tn["has_night"] and tn["current"]["energy"] == 17.9
        await client.send_json_auto_id({"type": "gridinsight/price/save", "preis": {"art": "supply", "product": "strom_tagnacht", "from": "2027-04-01"}})
        res = await client.receive_json()
        assert not res["success"] and "Preis" in res["error"]["message"]
        before = entry.runtime_data.db
        saved_price = (await call({"type": "gridinsight/price/save", "preis": {
            "art": "supply", "product": "strom_tagnacht", "from": "2027-04-01", "energy": "18,50", "energy_night": "16,10",
            "rabatt": "-4", "rabatt_night": "-3", "rabatt_until": "2028-03-31", "bezeichnung": "Preisänderung 2027"}}))["preis"]
        db = entry.runtime_data.db
        assert db is not before
        v = db.version_at(db.supply_products()["strom_tagnacht"]["versions"], date(2027, 4, 1))
        assert v["energy"] == 18.5 and v["base_fee_year"] == 21.0
        tmp_price = (await call({"type": "gridinsight/price/save", "preis": {"art": "feed_in", "product": "pv_oeko_plus", "from": "2026-12-01", "energy": "5"}}))["preis"]
        await call({"type": "gridinsight/price/delete", "preis_id": tmp_price["id"]})
        assert [p["id"] for p in (await call({"type": "gridinsight/prices"}))["preise"]] == [saved_price["id"]]

        # eigene Tarife: im Vergleich, Preisänderung möglich, als Vertrag übernehmen
        await client.send_json_auto_id({"type": "gridinsight/tariff/save", "tarif": {"art": "supply", "typ": "fixed", "name": ""}})
        res = await client.receive_json()
        assert not res["success"] and "Name" in res["error"]["message"]
        own = (await call({"type": "gridinsight/tariff/save", "tarif": {
            "art": "supply", "typ": "tagnacht", "name": "Anbieter X TagNacht", "energy": "14,9", "energy_night": "11,5", "base_fee_year": "48"}}))["tarif"]
        cmp2 = await call({"type": "gridinsight/compare"})
        mine = next(r for r in cmp2["results"] if r["product"] == own["id"])
        assert mine["name"] == "Anbieter X TagNacht" and mine["complete"] and mine["total"] > 0
        plist = await call({"type": "gridinsight/prices"})
        assert next(p for p in plist["produkte"] if p["product"] == own["id"])["user"]
        assert plist["tarife"][0]["id"] == own["id"] and not plist["tarife"][0]["in_use"]
        own_price = (await call({"type": "gridinsight/price/save", "preis": {"art": "supply", "product": own["id"], "from": "2027-01-01", "energy": "16"}}))["preis"]
        tmp_own = (await call({"type": "gridinsight/tariff/save", "tarif": {"art": "supply", "typ": "spot", "name": "Temp", "markup": "1"}}))["tarif"]
        await call({"type": "gridinsight/tariff/delete", "tarif_id": tmp_own["id"]})
        pv_own = (await call({"type": "gridinsight/tariff/save", "vertrag_ab": "2029-01-01", "tarif": {
            "art": "feed_in", "typ": "fixed", "name": "PV Anbieter Y", "energy": "6,5"}}))
        assert pv_own["reload"]
        await hass.async_block_till_done()
        coord = entry.runtime_data
        assert coord.feed_in_contracts[-1].product == pv_own["tarif"]["id"]
        await client.send_json_auto_id({"type": "gridinsight/tariff/delete", "tarif_id": pv_own["tarif"]["id"]})
        res = await client.receive_json()
        assert not res["success"] and "Vertrag" in res["error"]["message"]
        out["prices"] = await call({"type": "gridinsight/prices"})
        assert {t["name"]: t["in_use"] for t in out["prices"]["tarife"]} == {"Anbieter X TagNacht": False, "PV Anbieter Y": True}
        assert len(out["prices"]["preise"]) == 2
        # Einstellungen: eigener Tarif auswählbar
        res = await hass.config_entries.options.async_init(entry.entry_id)
        res = await hass.config_entries.options.async_configure(res["flow_id"], {"next_step_id": "add_supply"})
        choices = [o["value"] for v in res["data_schema"].schema.values() if hasattr(v, "config")
                   for o in v.config.get("options", []) if isinstance(o, dict)]
        assert own["id"] in choices, choices
        hass.config_entries.options.async_abort(res["flow_id"])

        if os.environ.get("GI_WRITE_HARNESS"):
            HARNESS.mkdir(exist_ok=True)
            (HARNESS / "data.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))

        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert len(entry.runtime_data.invoices) == 5
        assert len(entry.runtime_data.prices) == 2 and len(entry.runtime_data.tariffs) == 2
        assert own_price["product"] in entry.runtime_data.db.supply_products()
        assert entry.runtime_data.db.version_at(entry.runtime_data.db.supply_products()["strom_tagnacht"]["versions"], date(2027, 5, 1))["energy"] == 18.5

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_history_market_rate_limit(hass: HomeAssistant, freezer) -> None:
    """Blöcke zu drei Kalendermonaten, 429 wird wiederholt, Blöcke werden gemerkt."""
    import aiohttp

    from custom_components.gridinsight import coordinator as coord_mod

    freezer.move_to(dt_util.as_utc(datetime(2026, 12, 13, 20, 7, tzinfo=TZ)))
    with patch("custom_components.gridinsight.coordinator.async_read_statistics", fake_stats), patch(
        "custom_components.gridinsight.coordinator.GridInsightCoordinator.fetch_spot", fake_spot
    ):
        entry = await _setup(hass)
        await hass.async_block_till_done()
    coordinator = entry.runtime_data
    calls = []
    fail = {"n": 1}

    async def flaky(self, start, end, cache=None):
        calls.append((start, end))
        if fail["n"]:
            fail["n"] -= 1
            raise aiohttp.ClientResponseError(None, (), status=429)
        await fake_spot(self, start, end, cache)

    with patch.object(coord_mod, "HISTORY_PAUSE", 0), patch.object(coord_mod, "HISTORY_RETRY", (0, 0)), patch(
        "custom_components.gridinsight.coordinator.GridInsightCoordinator.fetch_spot", flaky
    ):
        from datetime import date

        _, notes = await coordinator.history_market(date(2026, 4, 1), date(2026, 12, 13), True)
        assert notes == []
        starts = [c[0] for c in calls]
        assert starts == [date(2026, 4, 1), date(2026, 4, 1), date(2026, 7, 1), date(2026, 10, 1)]
        calls.clear()
        # anderer Startpunkt im selben Block -> abgeschlossene Blöcke kommen aus dem Speicher
        await coordinator.history_market(date(2026, 5, 15), date(2026, 12, 13), True)
        assert [c[0] for c in calls] == [date(2026, 10, 1)]
    assert await hass.config_entries.async_unload(entry.entry_id)
