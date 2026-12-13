"""GridInsight – Stromkosten und Tarife für Home Assistant."""

from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime, time, timedelta
from pathlib import Path

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import (
    CONF_EXPORT_SENSOR,
    CONF_IMPORT_SENSOR,
    CUSTOM_TARIFF_FILE,
    DOMAIN,
    PANEL_ELEMENT,
    PANEL_URL,
    STATIC_URL,
    SERVICE_BACKFILL,
    SERVICE_CALCULATE,
)
from .coordinator import GridInsightCoordinator, HourlyMarket, async_read_statistics
from .tariff import TZ, TariffDB, calculate_period
from .websocket import async_register_commands

FRONTEND_DIR = Path(__file__).parent / "frontend"

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

BACKFILL_SCHEMA = vol.Schema(
    {
        vol.Required("config_entry_id"): cv.string,
        vol.Optional("ab"): cv.date,
    }
)

SERVICE_SCHEMA = vol.Schema(
    {
        vol.Required("config_entry_id"): cv.string,
        vol.Required("von"): cv.date,
        vol.Required("bis"): cv.date,
    }
)


async def async_load_db(hass: HomeAssistant) -> TariffDB:
    return await hass.async_add_executor_job(TariffDB.load, hass.config.path(CUSTOM_TARIFF_FILE))


async def async_setup(hass: HomeAssistant, config) -> bool:
    async_register_commands(hass)
    def _coordinator(call: ServiceCall) -> GridInsightCoordinator:
        entry = hass.config_entries.async_get_entry(call.data["config_entry_id"])
        if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError("Unbekannter GridInsight-Eintrag")
        return entry.runtime_data

    async def handle_calculate(call: ServiceCall) -> ServiceResponse:
        return await _calculate(hass, _coordinator(call), call.data["von"], call.data["bis"])

    async def handle_backfill(call: ServiceCall) -> ServiceResponse:
        ab = call.data.get("ab")
        start = datetime.combine(ab, time.min, TZ) if ab else None
        return await _coordinator(call).async_backfill(start)

    hass.services.async_register(
        DOMAIN,
        SERVICE_BACKFILL,
        handle_backfill,
        schema=BACKFILL_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_CALCULATE,
        handle_calculate,
        schema=SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    db = await async_load_db(hass)
    coordinator = GridInsightCoordinator(hass, entry, db)
    await coordinator.async_setup()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await _register_panel(hass)
    if coordinator.needs_backfill:
        # Erster Start: bisherige Kosten des Jahres aus der Statistik aufbauen
        entry.async_create_background_task(hass, _auto_backfill(coordinator), f"{DOMAIN}_backfill")
    return True


async def _register_panel(hass: HomeAssistant) -> None:
    """Seitenleisten-Panel "GridInsight" (einmal für alle Einträge)."""
    if "frontend" not in hass.config.components or getattr(hass, "http", None) is None:
        return
    from homeassistant.components import frontend, panel_custom
    from homeassistant.components.http import StaticPathConfig

    flags = hass.data.setdefault(DOMAIN, {})
    if not flags.get("static"):
        def newest() -> str:
            digest = hashlib.sha1()
            for p in sorted(FRONTEND_DIR.glob("*.js")):
                digest.update(p.read_bytes())
            return digest.hexdigest()[:10]

        version = await hass.async_add_executor_job(newest)
        flags["base"] = f"{STATIC_URL}/{version}"
        await hass.http.async_register_static_paths(
            [StaticPathConfig(flags["base"], str(FRONTEND_DIR), cache_headers=False)]
        )
        flags["static"] = True
    if PANEL_URL in hass.data.get(frontend.DATA_PANELS, {}):
        return
    await panel_custom.async_register_panel(
        hass,
        webcomponent_name=PANEL_ELEMENT,
        frontend_url_path=PANEL_URL,
        module_url=f"{flags['base']}/gridinsight-panel.js",
        sidebar_title="GridInsight",
        sidebar_icon="mdi:chart-timeline-variant-shimmer",
        require_admin=False,
        config={},
    )


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    from homeassistant.helpers.storage import Store

    from .coordinator import INVOICE_STORE_VERSION, invoice_store_key, price_store_key

    # erfasste Rechnungen und Preisänderungen gehören zum Eintrag -> mit entfernen
    await Store(hass, INVOICE_STORE_VERSION, invoice_store_key(entry.entry_id)).async_remove()
    await Store(hass, INVOICE_STORE_VERSION, price_store_key(entry.entry_id)).async_remove()
    if not [e for e in hass.config_entries.async_entries(DOMAIN) if e.entry_id != entry.entry_id]:
        if "frontend" in hass.config.components:
            from homeassistant.components import frontend

            frontend.async_remove_panel(hass, PANEL_URL)


async def _auto_backfill(coordinator: GridInsightCoordinator) -> None:
    try:
        await coordinator.async_backfill()
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("GridInsight: Statistik konnte nicht nachgeladen werden: %s", err)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_shutdown()
    return unloaded


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


# ---------------------------------------------------------------------------
# Service: Rechnung aus der Recorder-Statistik nachrechnen
# ---------------------------------------------------------------------------

async def _calculate(hass: HomeAssistant, coordinator: GridInsightCoordinator, von: date, bis: date) -> dict:
    if bis < von:
        raise ServiceValidationError("'bis' liegt vor 'von'")
    start = datetime.combine(von, time.min, TZ)
    end = datetime.combine(bis + timedelta(days=1), time.min, TZ)
    opts = coordinator.opts
    rows, skipped = await async_read_statistics(
        hass, {"import": opts.get(CONF_IMPORT_SENSOR), "export": opts.get(CONF_EXPORT_SENSOR)}, start, end
    )
    imports, exports = rows["import"], rows["export"]

    # Einspeisung im selben Kalenderjahr vor "von" (Staffeltarife, z. B. PV Öko+)
    export_year_kwh = 0.0
    year_start = datetime(von.year, 1, 1, tzinfo=TZ)
    if opts.get(CONF_EXPORT_SENSOR) and start > year_start:
        before, _ = await async_read_statistics(hass, {"export": opts.get(CONF_EXPORT_SENSOR)}, year_start, start, "day")
        export_year_kwh = sum(kwh for _, kwh in before["export"])

    if coordinator._uses("supply", "spot") or coordinator._uses("feed_in", "spot"):
        chunk = von
        while chunk <= bis:
            chunk_end = min(chunk + timedelta(days=30), bis)
            try:
                await coordinator.fetch_spot(chunk, chunk_end)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Spotpreise %s–%s nicht ladbar: %s", chunk, chunk_end, err)
            chunk = chunk_end + timedelta(days=1)

    invoice = await hass.async_add_executor_job(
        lambda: calculate_period(
            coordinator.db,
            start,
            end,
            imports,
            coordinator.supply_contracts,
            coordinator.settings,
            HourlyMarket(coordinator.market),
            exports,
            coordinator.feed_in_contracts if opts.get(CONF_EXPORT_SENSOR) else [],
            export_year_kwh,
        )
    )
    result = invoice.as_dict()
    result["hinweise"].extend(skipped)
    if not imports:
        result["hinweise"].append("Keine Langzeitstatistik für den Bezugszähler im Zeitraum gefunden")
    result["hinweise"].append(
        "Berechnung auf Basis stündlicher HA-Statistik; Spotpreise als Stundenmittel der 1/4-h-Preise"
    )
    return result
