"""GridInsight – Stromkosten und Tarife für Home Assistant."""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta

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
    SERVICE_CALCULATE,
)
from .coordinator import GridInsightCoordinator
from .tariff import TZ, TariffDB, calculate_period

_LOGGER = logging.getLogger(__name__)

MAX_HOURLY_KWH = 200.0  # mehr pro Stunde ist bei einem Haushalt ein Statistikfehler
PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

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
    async def handle_calculate(call: ServiceCall) -> ServiceResponse:
        entry = hass.config_entries.async_get_entry(call.data["config_entry_id"])
        if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError("Unbekannter GridInsight-Eintrag")
        coordinator: GridInsightCoordinator = entry.runtime_data
        return await _calculate(hass, coordinator, call.data["von"], call.data["bis"])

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
    return True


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

class _HourlyMarket:
    """Liefert für Stundenwerte den Mittelwert der vier Viertelstundenpreise."""

    def __init__(self, market) -> None:
        self._m = market

    def spot(self, when: datetime):
        prices = [p for _, p in self._m.spot_range(when, when + timedelta(hours=1))]
        return sum(prices) / len(prices) if prices else self._m.spot(when)

    def index(self, kind, product, month):
        return self._m.index(kind, product, month)


async def _calculate(hass: HomeAssistant, coordinator: GridInsightCoordinator, von: date, bis: date) -> dict:
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period

    if bis < von:
        raise ServiceValidationError("'bis' liegt vor 'von'")
    start = datetime.combine(von, time.min, TZ)
    end = datetime.combine(bis + timedelta(days=1), time.min, TZ)
    opts = coordinator.opts
    ids = {e for e in (opts.get(CONF_IMPORT_SENSOR), opts.get(CONF_EXPORT_SENSOR)) if e}

    stats = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, end, ids, "hour", None, {"change"}
    )

    skipped: list[str] = []

    def rows(entity: str | None) -> list[tuple[datetime, float]]:
        if not entity:
            return []
        out = []
        for row in stats.get(entity, []):
            ts = row["start"]
            when = datetime.fromtimestamp(ts, TZ) if isinstance(ts, (int, float)) else ts
            change = float(row.get("change") or 0.0)
            # Zurückgesetzte oder springende Statistik (z. B. "sum" fällt auf 0)
            # würde sonst riesige negative/positive Mengen erzeugen.
            if not 0.0 <= change <= MAX_HOURLY_KWH:
                skipped.append(f"{entity} {when:%d.%m.%Y %H:%M}: {change:.3f} kWh ignoriert (Statistik-Sprung)")
                continue
            out.append((when, change))
        return out

    imports = rows(opts.get(CONF_IMPORT_SENSOR))
    exports = rows(opts.get(CONF_EXPORT_SENSOR))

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
            _HourlyMarket(coordinator.market),
            exports,
            coordinator.feed_in_contracts if opts.get(CONF_EXPORT_SENSOR) else [],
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
