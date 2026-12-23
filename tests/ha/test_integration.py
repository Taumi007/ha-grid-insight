"""Integrationstest mit pytest-homeassistant-custom-component."""

from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util

from custom_components.gridinsight.const import DOMAIN

IMPORT = "sensor.bezug"
EXPORT = "sensor.einspeisung"
POWER = "sensor.leistung"


def _set(hass, entity, value, unit, dc):
    hass.states.async_set(entity, value, {"unit_of_measurement": unit, "device_class": dc, "state_class": "total_increasing"})


async def _create(hass: HomeAssistant):
    _set(hass, IMPORT, "1000.0", "kWh", "energy")
    _set(hass, EXPORT, "500.0", "kWh", "energy")
    hass.states.async_set(POWER, "2000", {"unit_of_measurement": "W", "device_class": "power"})
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Strom", "import_sensor": IMPORT, "export_sensor": EXPORT, "power_sensor": POWER, "power_invert": False}
    )
    assert result["step_id"] == "grid"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"grid": "vorarlberg_ne7", "meter": "drehstrom", "grid_tariff": "et", "smart_meter_15min": True, "feed_in_meter": "none"}
    )
    assert result["step_id"] == "supply"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"product": "strom_duo", "oeko_plus": True, "from": "2026-04-01"}
    )
    assert result["step_id"] == "feed_in"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"product": "pv_oeko_plus", "from": "2020-01-01"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return result["result"]


@pytest.fixture(autouse=True)
def no_network():
    async def fail(*args, **kwargs):
        raise OSError("kein Netz im Test")

    with patch("custom_components.gridinsight.coordinator.GridInsightCoordinator._fetch_text", fail), patch(
        "custom_components.gridinsight.coordinator.GridInsightCoordinator.fetch_spot", fail
    ):
        yield


async def test_full_flow_and_costs(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(datetime(2026, 12, 13, 20, 0, tzinfo=dt_util.get_time_zone("Europe/Vienna"))))
    await hass.config.async_set_time_zone("Europe/Vienna")
    entry = await _create(hass)
    assert entry.state is config_entries.ConfigEntryState.LOADED

    def val(eid):
        return hass.states.get(eid)

    states = {s.entity_id: s for s in hass.states.async_all("sensor")}
    price = val("sensor.strom_strompreis_inkl_nebenkosten")
    assert round(float(price.state), 5) == 0.19408
    assert float(val("sensor.strom_energiepreis").state) == 0.1212
    assert float(val("sensor.strom_jahrliche_fixkosten").state) == 158.42
    assert round(float(val("sensor.strom_kosten_pro_stunde").state), 4) == round(2 * 0.19408, 4)

    before = float(val("sensor.strom_stromkosten_heute").state)
    _set(hass, IMPORT, "1010.0", "kWh", "energy")
    await hass.async_block_till_done()
    after = float(val("sensor.strom_stromkosten_heute").state)
    assert round(after - before, 2) == round(10 * 0.19408, 2)
    assert val("sensor.strom_stromkosten_heute").attributes["bezug_kwh"] == 10.0
    assert round(float(val("sensor.strom_verbrauchskosten_gesamt").state), 4) == round(10 * 0.19408, 4)

    # PV Öko+: Bedingung erfüllt (Bezug mit Öko+), Preis 0 bis Werte eingetragen
    feed = val("sensor.strom_einspeisevergutung")
    assert feed.attributes["bedingung_erfuellt"] is True

    # Bilanz = Stromkosten minus Einspeiseerlös
    bal = val("sensor.strom_strombilanz_heute")
    assert bal.attributes["kosten_eur"] == round(after, 2)
    assert float(bal.state) == round(after - float(val("sensor.strom_einspeiseerlos_heute").state), 2)
    assert val("sensor.strom_strombilanz_jahr") is not None
    # Prognose: ohne Statistik Hochrechnung aus dem laufenden Jahr (oder zu wenig Daten)
    prog = val("sensor.strom_einspeiseerlos_prognose_jahr")
    assert prog is not None and prog.attributes["methode"] in ("linear", "zu_wenig_daten")

    # Tarifwechsel per Options-Flow
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "add_supply"})
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"product": "strom_flex", "oeko_plus": False, "from": "2026-12-01"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert len(entry.options["supply_contracts"]) == 2
    flex = val("sensor.strom_energiepreis")
    assert flex.attributes["produkt"].startswith("vkw Strom Flex")
    assert round(float(flex.state), 4) == round((24.853 * 1.1 + 1.20) * 1.2 / 100, 4)
    # Öko+ jetzt weg -> PV Öko+ Bedingung verletzt
    assert val("sensor.strom_einspeisevergutung").attributes["bedingung_erfuellt"] is False

    # Kosten des Tages bleiben nach Reload erhalten (Store)
    assert float(val("sensor.strom_stromkosten_heute").attributes["verbrauchsabhaengig_eur"]) > 0

    # Service Rechnung nachrechnen (ohne Statistik -> Hinweis)
    with patch("homeassistant.components.recorder.get_instance") as gi:
        async def run(fn, *args):
            return {}
        gi.return_value.async_add_executor_job = run
        resp = await hass.services.async_call(
            DOMAIN, "rechnung_berechnen", {"config_entry_id": entry.entry_id, "von": "2026-12-01", "bis": "2026-12-12"},
            blocking=True, return_response=True,
        )
    assert resp["bezug_kwh"] == 0
    assert any("Grundpreis" in p["position"] for p in resp["positionen"])

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_backfill_from_statistics(hass: HomeAssistant, freezer) -> None:
    tz = dt_util.get_time_zone("Europe/Vienna")
    freezer.move_to(dt_util.as_utc(datetime(2026, 12, 13, 20, 7, tzinfo=tz)))
    await hass.config.async_set_time_zone("Europe/Vienna")

    calls = []

    async def fake_stats(hass_, entities, start, end, period="hour"):
        calls.append(period)
        if period == "day":   # Prognose: Vorjahr mit 1 kWh/Tag
            first = datetime(2025, 1, 1, tzinfo=tz)
            return {"export": [(first + timedelta(days=i), 1.0) for i in range(365)]}, []
        if period == "hour":
            rows = {
                "import": [(datetime(2026, 12, 1, 20, tzinfo=tz), 10.0), (datetime(2026, 12, 13, 12, tzinfo=tz), 5.0)],
                "export": [(datetime(2026, 7, 1, 12, tzinfo=tz), 100.0)],
            }
            return rows, ["sensor.einspeisung 22.11.2026 23:00: -16330.464 kWh ignoriert (Statistik-Sprung)"]
        return {"import": [(datetime(2026, 12, 13, 20, 0, tzinfo=tz), 0.5)], "export": []}, []

    with patch("custom_components.gridinsight.coordinator.async_read_statistics", fake_stats):
        entry = await _create(hass)
        await hass.async_block_till_done()
        assert [c for c in calls if c != "day"] == ["hour", "5minute"]
        prog = hass.states.get("sensor.strom_einspeiseerlos_prognose_jahr")
        assert prog.attributes["methode"] == "vorjahr"
        assert prog.attributes["erwartet_rest_kwh"] == 18.0       # 14.–31.12.2025
        month = hass.states.get("sensor.strom_stromkosten_monat").attributes
        assert month["bezug_kwh"] == 15.5
        assert hass.states.get("sensor.strom_stromkosten_heute").attributes["bezug_kwh"] == 5.5
        assert hass.states.get("sensor.strom_einspeiseerlos_jahr").attributes["einspeisung_kwh"] == 100.0
        # Juli: PV Öko+ 9 ct
        assert float(hass.states.get("sensor.strom_einspeiseerlos_jahr").state) == 9.0

        # live weiterzählen ohne Doppelbuchung
        _set(hass, IMPORT, "1001.0", "kWh", "energy")
        await hass.async_block_till_done()
        assert hass.states.get("sensor.strom_stromkosten_heute").attributes["bezug_kwh"] == 6.5

        # Service: erneut aufbauen -> gleiche Werte, Hinweis auf Sprung
        resp = await hass.services.async_call(
            DOMAIN, "statistik_nachladen", {"config_entry_id": entry.entry_id}, blocking=True, return_response=True
        )
        assert resp["bezug_kwh"] == 15.5 and resp["einspeisung_kwh"] == 100.0
        assert "Statistik-Sprung" in resp["hinweise"][0]
        await hass.async_block_till_done()
        assert hass.states.get("sensor.strom_stromkosten_heute").attributes["bezug_kwh"] == 5.5

    assert await hass.config_entries.async_unload(entry.entry_id)
