"""Coordinator: Marktdaten laden, Zählerstände verfolgen, Kosten aufsummieren."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, time, timedelta
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_EXPORT_SENSOR,
    CONF_FEED_IN_CONTRACTS,
    CONF_FEED_IN_METER,
    CONF_GRID,
    CONF_GRID_TARIFF,
    CONF_IMPORT_SENSOR,
    CONF_METER,
    CONF_POWER_INVERT,
    CONF_POWER_SENSOR,
    CONF_SMART_METER,
    CONF_SPOT_ENTITY,
    CONF_SUPPLY_CONTRACTS,
    DEFAULT_GRID,
    DOMAIN,
)
from .forecast import remaining_kwh, revenue_forecast
from .invoices import normalize as normalize_invoice
from .prices import apply as apply_prices
from .prices import PriceError
from .prices import normalize as normalize_price
from .prices import normalize_tariff
from .market import (
    ENERGY_CHARTS_URL,
    VKW_FLEX_URL,
    VKW_PV_FLEX_URL,
    MarketCache,
    parse_energy_charts,
    parse_flex_index,
    parse_pv_flex_tariffs,
)
from .tariff import (
    TZ,
    Contract,
    CustomerSettings,
    FeedInPrice,
    PriceUnavailable,
    SupplyPrice,
    TariffDB,
    active_contract,
    feed_in_price,
    feed_in_split,
    fixed_costs,
    fixed_costs_between,
    supply_price,
)

_LOGGER = logging.getLogger(__name__)

# Energy-Charts begrenzt die Abfragerate: Pause zwischen Blöcken, Wartezeiten bei 429
HISTORY_PAUSE = 2.0
HISTORY_RETRY = (10.0, 30.0)


def _add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)

STORE_VERSION = 1
INVOICE_STORE_VERSION = 1


def price_store_key(entry_id: str) -> str:
    return f"{DOMAIN}.{entry_id}.preise"


def invoice_store_key(entry_id: str) -> str:
    """Eigener Speicher für erfasste Rechnungen (bleibt lokal in HA)."""
    return f"{DOMAIN}.{entry_id}.rechnungen"
PERIODS = ("day", "month", "year")
# Plausibilitätsgrenze für einen einzelnen Zählersprung (z.B. nach Zählertausch)
MAX_STEP_KWH = 200.0


async def async_read_statistics(
    hass: HomeAssistant, entities: dict[str, str], start: datetime, end: datetime, period: str = "hour"
) -> tuple[dict[str, list[tuple[datetime, float]]], list[str]]:
    """Mengen je Zeitraum aus der Langzeitstatistik (kind -> [(Start, kWh)]).

    Sprünge der Statistik (negativ oder > MAX_STEP_KWH, z. B. zurückgesetzte
    "sum") werden verworfen und als Hinweis zurückgegeben.
    """
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period

    ids = {e for e in entities.values() if e}
    result: dict[str, list[tuple[datetime, float]]] = {k: [] for k in entities}
    skipped: list[str] = []
    if not ids or end <= start:
        return result, skipped
    stats = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, end, ids, period, None, {"change"}
    )
    for kind, entity in entities.items():
        if not entity:
            continue
        for row in stats.get(entity, []):
            ts = row["start"]
            when = datetime.fromtimestamp(ts, TZ) if isinstance(ts, (int, float)) else ts.astimezone(TZ)
            change = float(row.get("change") or 0.0)
            if not 0.0 <= change <= MAX_STEP_KWH:
                skipped.append(f"{entity} {when:%d.%m.%Y %H:%M}: {change:.3f} kWh ignoriert (Statistik-Sprung)")
                continue
            if change:
                result[kind].append((when, change))
    return result, skipped


class HourlyMarket:
    """Für Stundenwerte: Mittelwert der vier Viertelstunden-Spotpreise."""

    def __init__(self, market: MarketCache) -> None:
        self._m = market

    def spot(self, when: datetime):
        prices = [p for _, p in self._m.spot_range(when, when + timedelta(hours=1))]
        return sum(prices) / len(prices) if prices else self._m.spot(when)

    def index(self, kind, product, month):
        return self._m.index(kind, product, month)


def period_key(period: str, local: datetime) -> str:
    if period == "day":
        return local.date().isoformat()
    if period == "month":
        return f"{local.year:04d}-{local.month:02d}"
    if period == "year":
        return f"{local.year:04d}"
    return "all"


def period_start(period: str, local: datetime) -> datetime:
    if period == "day":
        return datetime.combine(local.date(), time.min, TZ)
    if period == "month":
        return datetime(local.year, local.month, 1, tzinfo=TZ)
    return datetime(local.year, 1, 1, tzinfo=TZ)


def _empty_acc(key: str) -> dict[str, Any]:
    return {"key": key, "kwh": 0.0, "net": {}, "gross": 0.0}


def settings_from_options(options: dict) -> CustomerSettings:
    return CustomerSettings(
        grid=options.get(CONF_GRID, DEFAULT_GRID),
        meter=options.get(CONF_METER, "drehstrom"),
        grid_tariff=options.get(CONF_GRID_TARIFF, "et"),
        smart_meter_15min=options.get(CONF_SMART_METER, True),
        feed_in_meter=options.get(CONF_FEED_IN_METER, "none"),
    )


class GridInsightCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Berechnet Preise und summiert Kosten aus Zählerständen."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, db: TariffDB) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=1),
        )
        self.base_db = db
        self.db = db
        self.opts = dict(entry.options)
        self.settings = settings_from_options(self.opts)
        self.supply_contracts = [Contract.from_dict(c) for c in self.opts.get(CONF_SUPPLY_CONTRACTS, [])]
        self.feed_in_contracts = [Contract.from_dict(c) for c in self.opts.get(CONF_FEED_IN_CONTRACTS, [])]
        self.market = MarketCache()
        self._history = MarketCache(max_age_days=None)
        self._history_chunks: set[tuple[str, str]] = set()
        self._history_lock = asyncio.Lock()
        self.panel_cache: dict[Any, tuple[datetime, Any]] = {}
        self._store: Store = Store(hass, STORE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._invoice_store: Store = Store(hass, INVOICE_STORE_VERSION, invoice_store_key(entry.entry_id))
        self.invoices: list[dict[str, Any]] = []
        self._price_store: Store = Store(hass, INVOICE_STORE_VERSION, price_store_key(entry.entry_id))
        self.prices: list[dict[str, Any]] = []
        self.tariffs: list[dict[str, Any]] = []     # eigene Tarife (gleicher Speicher)
        self.tariff_db = db                          # Basis + eigene Tarife, ohne Preisänderungen
        self._state: dict[str, Any] = {"last": {}, "acc": {"import": {}, "export": {}}}
        self._fetched: dict[str, datetime] = {}
        self._unsubs: list = []
        self.power_kw: float | None = None
        self.forecast: dict[str, Any] | None = None   # Rest-des-Jahres-Erwartung (Einspeisung)

    # ------------------------------------------------------------------
    # Lebenszyklus
    # ------------------------------------------------------------------
    @property
    def has_feed_in(self) -> bool:
        return bool(self.opts.get(CONF_EXPORT_SENSOR)) and bool(self.feed_in_contracts)

    @property
    def _feed_in_for_fees(self) -> list:
        """Einspeiseverträge für den Messpreis des Einspeisezählers (nur solange einer läuft)."""
        return self.feed_in_contracts if self.has_feed_in else []

    def _uses(self, kind: str, ptype: str) -> bool:
        contracts = self.supply_contracts if kind == "supply" else self.feed_in_contracts
        products = self.db.supply_products() if kind == "supply" else self.db.feed_in_products()
        return any(products.get(c.product, {}).get("type") == ptype for c in contracts)

    async def async_save_invoice(self, data: dict[str, Any]) -> dict[str, Any]:
        """Rechnung anlegen oder (gleiche id) ersetzen. InvoiceError bei ungültiger Eingabe."""
        invoice = normalize_invoice(data)
        self.invoices = [i for i in self.invoices if i["id"] != invoice["id"]] + [invoice]
        self.invoices.sort(key=lambda i: (i["von"], i["art"]))
        await self._invoice_store.async_save({"rechnungen": self.invoices})
        return invoice

    async def async_delete_invoice(self, invoice_id: str) -> bool:
        before = len(self.invoices)
        self.invoices = [i for i in self.invoices if i["id"] != invoice_id]
        if len(self.invoices) == before:
            return False
        await self._invoice_store.async_save({"rechnungen": self.invoices})
        return True

    def _apply_prices(self) -> None:
        """Eigene Tarife und Preisänderungen über die Tarifdaten legen; Zwischenergebnisse verwerfen."""
        base = self.base_db.data
        self.tariff_db = TariffDB(apply_prices(base, [], self.tariffs)) if self.tariffs else self.base_db
        self.db = TariffDB(apply_prices(base, self.prices, self.tariffs)) if self.prices or self.tariffs else self.base_db
        self.panel_cache.clear()

    async def _save_prices(self) -> None:
        await self._price_store.async_save({"preise": self.prices, "tarife": self.tariffs})

    async def async_save_price(self, data: dict[str, Any]) -> dict[str, Any]:
        """Preisänderung anlegen/ersetzen. PriceError bei ungültiger Eingabe."""
        entry = normalize_price(data, self.tariff_db)
        self.prices = sorted([p for p in self.prices if p["id"] != entry["id"]] + [entry], key=lambda p: (p["from"], p["product"]))
        await self._save_prices()
        self._apply_prices()
        await self.async_request_refresh()
        return entry

    async def async_delete_price(self, price_id: str) -> bool:
        before = len(self.prices)
        self.prices = [p for p in self.prices if p["id"] != price_id]
        if len(self.prices) == before:
            return False
        await self._save_prices()
        self._apply_prices()
        await self.async_request_refresh()
        return True

    def tariff_in_use(self, tariff_id: str) -> bool:
        return any(c.product == tariff_id for c in self.supply_contracts + self.feed_in_contracts)

    async def async_save_tariff(
        self, data: dict[str, Any], contract_from: str | None = None, oeko_plus: bool = False
    ) -> dict[str, Any]:
        """Eigenen Tarif anlegen/ersetzen; optional ab einem Datum als Vertrag übernehmen.

        Mit Vertrag werden die Einstellungen geändert -> die Integration lädt neu.
        """
        tariff = normalize_tariff(data, self.tariffs)
        old = next((t for t in self.tariffs if t["id"] == tariff["id"]), None)
        if old and old["typ"] != tariff["typ"] and any(p["product"] == tariff["id"] for p in self.prices):
            raise PriceError("Preismodell nicht änderbar, solange es Preisänderungen dafür gibt")
        start = None
        if contract_from:
            try:
                start = date.fromisoformat(contract_from)
            except ValueError as err:
                raise PriceError("Vertrag ab: Datum im Format JJJJ-MM-TT") from err
        self.tariffs = sorted([t for t in self.tariffs if t["id"] != tariff["id"]] + [tariff], key=lambda t: t["name"].casefold())
        await self._save_prices()
        self._apply_prices()
        if start is not None:
            key = CONF_SUPPLY_CONTRACTS if tariff["art"] == "supply" else CONF_FEED_IN_CONTRACTS
            opts = dict(self.config_entry.options)
            contracts = [c for c in opts.get(key, []) if c["from"] != start.isoformat()]
            contracts.append({"from": start.isoformat(), "product": tariff["id"],
                              "oeko_plus": bool(oeko_plus) and tariff["art"] == "supply"})
            opts[key] = sorted(contracts, key=lambda c: c["from"])
            self.hass.config_entries.async_update_entry(self.config_entry, options=opts)  # lädt neu
        else:
            await self.async_request_refresh()
        return tariff

    async def async_delete_tariff(self, tariff_id: str) -> bool:
        """Eigenen Tarif samt seinen Preisänderungen löschen. PriceError, solange ein Vertrag ihn nutzt."""
        if not any(t["id"] == tariff_id for t in self.tariffs):
            return False
        if self.tariff_in_use(tariff_id):
            raise PriceError("Der Tarif ist als Vertrag eingetragen – erst den Vertrag in den Einstellungen entfernen")
        self.tariffs = [t for t in self.tariffs if t["id"] != tariff_id]
        self.prices = [p for p in self.prices if p["product"] != tariff_id]
        await self._save_prices()
        self._apply_prices()
        await self.async_request_refresh()
        return True

    async def async_setup(self) -> None:
        stored_prices = await self._price_store.async_load()
        self.prices = list((stored_prices or {}).get("preise", []))
        self.tariffs = list((stored_prices or {}).get("tarife", []))
        if self.prices or self.tariffs:
            self._apply_prices()
        stored_invoices = await self._invoice_store.async_load()
        self.invoices = list((stored_invoices or {}).get("rechnungen", []))
        stored = await self._store.async_load()
        if stored:
            self._state.update(
                {k: v for k, v in stored.items() if k in ("last", "acc", "backfilled", "export_year_offset")}
            )
            self.market.load_dict(stored.get("market"))
        tracked = [e for e in (self.opts.get(CONF_IMPORT_SENSOR), self.opts.get(CONF_EXPORT_SENSOR)) if e]
        self._unsubs.append(async_track_state_change_event(self.hass, tracked, self._on_energy_change))
        if power := self.opts.get(CONF_POWER_SENSOR):
            self._unsubs.append(async_track_state_change_event(self.hass, [power], self._on_power_change))
            self._read_power(self.hass.states.get(power))
        # Startwerte übernehmen (ohne Kostenbuchung, falls kein gespeicherter Stand)
        for kind, entity in (("import", self.opts.get(CONF_IMPORT_SENSOR)), ("export", self.opts.get(CONF_EXPORT_SENSOR))):
            if entity:
                self._handle_reading(kind, self.hass.states.get(entity))

    @property
    def needs_backfill(self) -> bool:
        return not self._state.get("backfilled")

    async def async_backfill(self, start: datetime | None = None) -> dict[str, Any]:
        """Kostenzähler (Tag/Monat/Jahr/Gesamt) aus der Langzeitstatistik neu aufbauen.

        Standard: ab 1.1. des laufenden Jahres.  Ganze Stunden aus der
        Stundenstatistik, die laufende Stunde aus der 5-Minuten-Statistik;
        danach zählt die Integration live weiter.
        """
        now = dt_util.now().astimezone(TZ)
        start = (start or datetime(now.year, 1, 1, tzinfo=TZ)).astimezone(TZ)
        hour = now.replace(minute=0, second=0, microsecond=0)
        five = now.replace(minute=now.minute - now.minute % 5, second=0, microsecond=0)
        entities = {"import": self.opts.get(CONF_IMPORT_SENSOR), "export": self.opts.get(CONF_EXPORT_SENSOR)}
        hourly, skipped = await async_read_statistics(self.hass, entities, start, hour, "hour")
        recent, skipped2 = await async_read_statistics(self.hass, entities, hour, five, "5minute")

        if self._uses("supply", "spot") or self._uses("feed_in", "spot"):
            day = start.date()
            while day <= now.date():
                chunk_end = min(day + timedelta(days=30), now.date())
                try:
                    await self.fetch_spot(day, chunk_end)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("Spotpreise %s–%s nicht ladbar: %s", day, chunk_end, err)
                day = chunk_end + timedelta(days=1)

        # Einspeisung im selben Jahr vor dem Startpunkt (für Staffeltarife)
        year_start = datetime(start.year, 1, 1, tzinfo=TZ)
        offset = 0.0
        if start > year_start and entities["export"]:
            before, _ = await async_read_statistics(self.hass, {"export": entities["export"]}, year_start, start, "day")
            offset = sum(kwh for _, kwh in before["export"])
        self._state["export_year_offset"] = {"year": start.year, "kwh": offset}

        self._state["acc"] = {"import": {}, "export": {}}
        booked = {"import": 0.0, "export": 0.0}
        for kind in ("import", "export"):
            if kind == "export" and not self.feed_in_contracts:
                continue
            for when, kwh in hourly[kind]:
                self._book(kind, kwh, when, hourly_market=True)
                booked[kind] += kwh
            for when, kwh in recent[kind]:
                self._book(kind, kwh, when)
                booked[kind] += kwh
        # Live weiterzählen ab dem aktuellen Zählerstand (Rest seit dem
        # letzten 5-Minuten-Block geht verloren: wenige Wh).
        for kind, entity in entities.items():
            if entity and (value := self._to_kwh(self.hass.states.get(entity))) is not None:
                self._state["last"][kind] = value
        self._state["backfilled"] = now.isoformat()
        await self._store.async_save(self._store_data())
        self.async_set_updated_data(self._snapshot())
        result = {
            "ab": start.isoformat(),
            "bezug_kwh": round(booked["import"], 3),
            "einspeisung_kwh": round(booked["export"], 3),
            "hinweise": skipped + skipped2,
        }
        _LOGGER.info("GridInsight: Statistik nachgeladen: %s", result)
        return result

    async def async_shutdown(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        await self._store.async_save(self._store_data())
        await super().async_shutdown()

    def _store_data(self) -> dict[str, Any]:
        return {**self._state, "market": self.market.as_dict()}

    def _schedule_save(self) -> None:
        self._store.async_delay_save(self._store_data, 60)

    # ------------------------------------------------------------------
    # Zählerstände
    # ------------------------------------------------------------------
    @staticmethod
    def _to_kwh(state) -> float | None:
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE, ""):
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        unit = (state.attributes.get("unit_of_measurement") or "kWh").lower()
        if unit == "wh":
            value /= 1000
        elif unit == "mwh":
            value *= 1000
        return value

    @callback
    def _on_energy_change(self, event: Event[EventStateChangedData]) -> None:
        entity = event.data["entity_id"]
        kind = "import" if entity == self.opts.get(CONF_IMPORT_SENSOR) else "export"
        if self._handle_reading(kind, event.data["new_state"]):
            self._schedule_save()
            self.async_set_updated_data(self._snapshot())

    def _handle_reading(self, kind: str, state) -> bool:
        value = self._to_kwh(state)
        if value is None:
            return False
        last = self._state["last"].get(kind)
        self._state["last"][kind] = value
        if last is None:
            return False
        delta = value - last
        if delta <= 0:
            if delta < 0:
                _LOGGER.info("%s: Zählerstand gesunken (%s -> %s), werte als Reset", kind, last, value)
            return False
        if delta > MAX_STEP_KWH:
            _LOGGER.warning("%s: Sprung von %.1f kWh ignoriert", kind, delta)
            return False
        self._book(kind, delta, dt_util.now())
        return True

    def _book(self, kind: str, kwh: float, when: datetime, hourly_market: bool = False) -> None:
        local = when.astimezone(TZ)
        accs = self._state["acc"][kind]
        market = HourlyMarket(self.market) if hourly_market else self.market
        try:
            if kind == "import":
                price = supply_price(
                    self.db, when, self.supply_contracts, self.settings, market, allow_missing_energy=True
                )
                if price.energy_missing and not hourly_market:
                    _LOGGER.warning("Energiepreis fehlt (%s) – nur Netz/Abgaben gebucht", price.energy_missing)
                comps = {k: kwh * v / 100 for k, v in price.components().items()}
                gross = price.gross(sum(comps.values()))
            else:
                parts = feed_in_split(
                    self.db, when, self.feed_in_contracts, self.supply_contracts, market, kwh,
                    self.export_year_kwh(local),
                )
                comps = {"verguetung": sum(part * fp.price / 100 for fp, part in parts)}
                gross = comps["verguetung"]
        except PriceUnavailable as err:
            _LOGGER.debug("Keine Kostenbuchung für %s: %s", kind, err)
            comps, gross = {}, 0.0
        for period in (*PERIODS, "total"):
            key = period_key(period, local)
            acc = accs.get(period)
            if not acc or acc.get("key") != key:
                acc = accs[period] = _empty_acc(key)
            acc["kwh"] += kwh
            acc["gross"] += gross
            for comp, value in comps.items():
                acc["net"][comp] = acc["net"].get(comp, 0.0) + value

    def export_year_kwh(self, local: datetime) -> float:
        """Im Kalenderjahr bereits eingespeiste kWh (für Staffeltarife)."""
        total = self.acc("export", "year", local)["kwh"]
        offset = self._state.get("export_year_offset") or {}
        if offset.get("year") == local.year:
            total += float(offset.get("kwh", 0.0))
        return total

    def acc(self, kind: str, period: str, now: datetime | None = None) -> dict[str, Any]:
        local = (now or dt_util.now()).astimezone(TZ)
        acc = self._state["acc"][kind].get(period)
        key = period_key(period, local)
        if not acc or acc.get("key") != key:
            return _empty_acc(key)
        return acc

    # ------------------------------------------------------------------
    # Leistung
    # ------------------------------------------------------------------
    @callback
    def _on_power_change(self, event: Event[EventStateChangedData]) -> None:
        self._read_power(event.data["new_state"])
        self.async_set_updated_data(self._snapshot())

    def _read_power(self, state) -> None:
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            self.power_kw = None
            return
        try:
            value = float(state.state)
        except ValueError:
            self.power_kw = None
            return
        unit = (state.attributes.get("unit_of_measurement") or "W").lower()
        kw = value / 1000 if unit == "w" else value * 1000 if unit == "mw" else value
        self.power_kw = -kw if self.opts.get(CONF_POWER_INVERT) else kw

    # ------------------------------------------------------------------
    # Marktdaten
    # ------------------------------------------------------------------
    def _due(self, key: str, every: timedelta) -> bool:
        last = self._fetched.get(key)
        return last is None or dt_util.utcnow() - last >= every

    async def _fetch_text(self, url: str) -> str:
        session = async_get_clientsession(self.hass)
        async with session.get(url, timeout=30) as resp:
            resp.raise_for_status()
            return await resp.text()

    async def fetch_spot(self, start: date, end: date, cache: MarketCache | None = None) -> None:
        session = async_get_clientsession(self.hass)
        params = {"bzn": "AT", "start": start.isoformat(), "end": end.isoformat()}
        async with session.get(ENERGY_CHARTS_URL, params=params, timeout=30) as resp:
            resp.raise_for_status()
            payload = await resp.json(content_type=None)
        (cache or self.market).add_spot(parse_energy_charts(payload))

    async def history_market(self, start: date, end: date, need_spot: bool) -> tuple[MarketCache, list[str]]:
        """Marktdaten für längere Zeiträume (Panel: Monate, Tarifvergleich).

        Spotpreise werden in Blöcken zu drei Kalendermonaten geladen (gleiche
        Blöcke für alle Aufrufer), nacheinander mit Pause, bei 429 mit
        Wiederholung.  Abgeschlossene Blöcke bleiben im Speicher.
        """
        hist = self._history
        hist.indices = self.market.indices
        notes: list[str] = []
        if need_spot:
            async with self._history_lock:
                today = dt_util.now().astimezone(TZ).date()
                day = date(start.year, (start.month - 1) // 3 * 3 + 1, 1)  # Quartalsanfang
                first_request = True
                while day <= end:
                    nxt = _add_months(day, 3)
                    chunk_end = min(nxt - timedelta(days=1), today + timedelta(days=1))
                    key = (day.isoformat(), (nxt - timedelta(days=1)).isoformat())
                    if key not in self._history_chunks:
                        if not first_request:
                            await asyncio.sleep(HISTORY_PAUSE)
                        first_request = False
                        try:
                            await self._fetch_spot_retry(day, chunk_end, hist)
                            if nxt <= today - timedelta(days=1):
                                self._history_chunks.add(key)
                        except Exception as err:  # noqa: BLE001
                            reason = f"HTTP {err.status}" if isinstance(err, aiohttp.ClientResponseError) else str(err) or type(err).__name__
                            notes.append(f"Spotpreise {day:%m.%Y}–{chunk_end:%m.%Y} nicht ladbar ({reason})")
                    day = nxt
            hist.add_spot({k: v for k, v in self.market.spot_range(
                datetime.combine(start, time.min, TZ), datetime.combine(end + timedelta(days=2), time.min, TZ))})
        return hist, notes

    async def _fetch_spot_retry(self, start: date, end: date, cache: MarketCache) -> None:
        for wait in (*HISTORY_RETRY, None):
            try:
                await self.fetch_spot(start, end, cache)
                return
            except aiohttp.ClientResponseError as err:
                if err.status != 429 or wait is None:
                    raise
                await asyncio.sleep(wait)

    async def _refresh_market(self) -> None:
        now = dt_util.now().astimezone(TZ)
        needs_spot = self._uses("supply", "spot") or self._uses("feed_in", "spot")
        if spot_entity := self.opts.get(CONF_SPOT_ENTITY):
            self.market.spot_override = self._spot_from_entity(spot_entity)
        elif needs_spot:
            last = self.market.spot_last
            have_tomorrow = last is not None and last.astimezone(TZ).date() > now.date()
            missing_now = self.market.spot(now) is None
            if (missing_now or (not have_tomorrow and now.hour >= 13)) and self._due("spot", timedelta(minutes=20)):
                self._fetched["spot"] = dt_util.utcnow()
                try:
                    await self.fetch_spot(now.date() - timedelta(days=1), now.date() + timedelta(days=1))
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("Spotpreise konnten nicht geladen werden: %s", err)

        if self._uses("supply", "monthly_index") and self._due("flex", timedelta(hours=6)):
            self._fetched["flex"] = dt_util.utcnow()
            try:
                values = parse_flex_index(await self._fetch_text(VKW_FLEX_URL))
                if values:
                    for product in {c.product for c in self.supply_contracts}:
                        if self.db.supply_products().get(product, {}).get("type") == "monthly_index":
                            self.market.set_index("supply", product, values)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Strom-Flex-Preise konnten nicht geladen werden: %s", err)

        if self._uses("feed_in", "monthly_index") and self._due("pv_flex", timedelta(hours=6)):
            self._fetched["pv_flex"] = dt_util.utcnow()
            try:
                tariffs = parse_pv_flex_tariffs(await self._fetch_text(VKW_PV_FLEX_URL))
                for product in {c.product for c in self.feed_in_contracts}:
                    pdef = self.db.feed_in_products().get(product, {})
                    if pdef.get("type") != "monthly_index":
                        continue
                    index = {}
                    for month, tariff in tariffs.items():
                        version = self.db.version_at(pdef["versions"], date.fromisoformat(month + "-01"))
                        index[month] = tariff + float((version or {}).get("deduction", 0.0))
                    self.market.set_index("feed_in", product, index)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("PV-Flex-Tarife konnten nicht geladen werden: %s", err)

    async def _refresh_forecast(self) -> None:
        """Erwartete Einspeisung bis Jahresende (aus dem Vorjahr), alle 6 Stunden."""
        export = self.opts.get(CONF_EXPORT_SENSOR)
        if not self.has_feed_in or not export:
            return
        local = dt_util.now().astimezone(TZ)
        today = local.date()
        if (self.forecast or {}).get("tag") == today.isoformat() and not self._due("forecast", timedelta(hours=6)):
            return
        self._fetched["forecast"] = dt_util.utcnow()
        try:
            stats, _ = await async_read_statistics(
                self.hass, {"export": export},
                datetime(today.year - 1, 1, 1, tzinfo=TZ), datetime.combine(today, time.min, TZ), "day",
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Statistik für die Prognose nicht lesbar: %s", err)
            stats = {"export": []}
        daily = [(when.date(), kwh) for when, kwh in stats["export"]]
        year_kwh = self.export_year_kwh(local)
        months, method, basis = remaining_kwh(today, daily, year_kwh)
        current = None
        try:
            current = feed_in_price(
                self.db, dt_util.now(), self.feed_in_contracts, self.supply_contracts, self.market, year_kwh
            )
        except PriceUnavailable:
            pass

        def price_for(day: date, kwh_before: float) -> tuple[float, bool]:
            when = datetime.combine(day, time(12), TZ)
            try:
                fp = feed_in_price(self.db, when, self.feed_in_contracts, self.supply_contracts, self.market, kwh_before)
                return fp.price, fp.estimated
            except PriceUnavailable:
                return (current.price if current else 0.0), True

        result = revenue_forecast(today, months, year_kwh, price_for)
        self.forecast = {
            "tag": today.isoformat(),
            "methode": method,
            "basis": basis,
            "rest_kwh": result["kwh"],
            "rest_eur": result["eur"],
            "geschaetzt": bool(result["geschaetzt"]),
            "monate": {m: round(v, 1) for m, v in sorted(months.items())},
        }

    def _spot_from_entity(self, entity_id: str) -> float | None:
        state = self.hass.states.get(entity_id)
        if state is None:
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        unit = (state.attributes.get("unit_of_measurement") or "").replace(" ", "").lower()
        if unit in ("eur/mwh", "€/mwh"):
            return value / 10
        if unit in ("eur/kwh", "€/kwh"):
            return value * 100
        return value  # ct/kWh

    async def _async_update_data(self) -> dict[str, Any]:
        await self._refresh_market()
        await self._refresh_forecast()
        self._schedule_save()
        return self._snapshot()

    # ------------------------------------------------------------------
    # Momentaufnahme für die Sensoren
    # ------------------------------------------------------------------
    def _snapshot(self) -> dict[str, Any]:
        now = dt_util.now()
        local = now.astimezone(TZ)
        data: dict[str, Any] = {"now": local}

        price: SupplyPrice | None = None
        try:
            price = supply_price(self.db, now, self.supply_contracts, self.settings, self.market)
        except PriceUnavailable as err:
            data["supply_error"] = str(err)
        data["supply"] = price

        fc = fixed_costs(self.db, local.date(), self.supply_contracts, self.settings, self._feed_in_for_fees)
        data["fixed"] = fc

        periods: dict[str, Any] = {}
        for period in PERIODS:
            start = period_start(period, local)
            comps, fixed_net, fixed_gross = fixed_costs_between(
                self.db, start, now, self.supply_contracts, self.settings, self._feed_in_for_fees
            )
            acc = self.acc("import", period, now)
            periods[period] = {
                "start": start,
                "kwh": acc["kwh"],
                "variable_gross": acc["gross"],
                "variable_net": acc["net"],
                "fixed_gross": fixed_gross,
                "fixed_net": comps,
                "total_gross": acc["gross"] + fixed_gross,
            }
        data["periods"] = periods
        data["import_total"] = self._state["acc"]["import"].get("total", _empty_acc("all"))

        if self.opts.get(CONF_EXPORT_SENSOR) and self.feed_in_contracts:
            fp: FeedInPrice | None = None
            try:
                fp = feed_in_price(
                    self.db, now, self.feed_in_contracts, self.supply_contracts, self.market,
                    self.export_year_kwh(local),
                )
            except PriceUnavailable as err:
                data["feed_in_error"] = str(err)
            data["feed_in"] = fp
            data["feed_in_periods"] = {
                period: {
                    "start": period_start(period, local),
                    "kwh": self.acc("export", period, now)["kwh"],
                    "revenue": self.acc("export", period, now)["gross"],
                }
                for period in PERIODS
            }
            data["export_total"] = self._state["acc"]["export"].get("total", _empty_acc("all"))
            data["feed_in_forecast"] = self.forecast
        data["power_kw"] = self.power_kw
        data["contract"] = active_contract(self.supply_contracts, local.date())
        data["feed_in_contract"] = active_contract(self.feed_in_contracts, local.date())
        return data
