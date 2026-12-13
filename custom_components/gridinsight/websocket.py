"""WebSocket-API für das GridInsight-Panel."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import CONF_EXPORT_SENSOR, CONF_IMPORT_SENSOR, DOMAIN
from .coordinator import GridInsightCoordinator, HourlyMarket, async_read_statistics
from .invoices import InvoiceError, compare_invoice, period_bounds
from .prices import PriceError, editable_products
from .tariff import (
    TZ,
    Contract,
    PriceUnavailable,
    active_contract,
    calculate_period,
    feed_in_price,
    supply_price,
)

# Arbeitspreis-Bestandteile -> Gruppen der Rechnung
COMP_GROUP = {
    "energie": "energie",
    "oeko_plus": "energie",
    "netznutzung": "netz",
    "netzverlust": "netz",
    "erneuerbaren_foerderbeitrag": "abgaben",
    "elektrizitaetsabgabe": "abgaben",
}
CACHE_TTL = timedelta(minutes=10)


def async_register_commands(hass: HomeAssistant) -> None:
    for cmd in (ws_entries, ws_overview, ws_price_curve, ws_months, ws_compare,
                ws_consumption, ws_invoices, ws_invoice_save, ws_invoice_delete,
                ws_prices, ws_price_save, ws_price_delete, ws_tariff_save, ws_tariff_delete):
        websocket_api.async_register_command(hass, cmd)


def _coordinator(hass: HomeAssistant, entry_id: str | None) -> GridInsightCoordinator | None:
    entries = [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]
    for entry in entries:
        if entry_id in (None, entry.entry_id):
            return entry.runtime_data
    return None


def _r(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


def _contract(db, c: Contract | None, kind: str) -> dict | None:
    if c is None:
        return None
    products = db.supply_products() if kind == "supply" else db.feed_in_products()
    p = products.get(c.product, {})
    return {"from": c.start.isoformat(), "product": c.product, "name": p.get("name", c.product),
            "type": p.get("type"), "oeko_plus": c.oeko_plus}


def _tariffs_in(db, contracts: list[Contract], von: date, bis: date, kind: str) -> list[str]:
    """Namen der Verträge, die im Zeitraum [von, bis] gelten (in zeitlicher Folge)."""
    ordered = sorted(contracts, key=lambda c: c.start)
    active = [c for i, c in enumerate(ordered)
              if c.start <= bis and (i + 1 == len(ordered) or ordered[i + 1].start > von)]
    names: list[str] = []
    for c in active:
        name = (_contract(db, c, kind) or {}).get("name", c.product)
        if c.oeko_plus and "Öko" not in name:
            name += " Öko+"
        if name not in names:
            names.append(name)
    return names


def _price_parts(price) -> dict[str, float]:
    """ct/kWh brutto je Gruppe (USt anteilig in den Gruppen) + USt separat."""
    parts: dict[str, float] = defaultdict(float)
    for comp, value in price.components().items():
        parts[COMP_GROUP[comp]] += value
    out = {k: round(v, 4) for k, v in parts.items()}
    out["ust"] = round(price.total * price.vat_rate, 4)
    return out


def _cached(coordinator: GridInsightCoordinator, key: Any):
    hit = coordinator.panel_cache.get(key)
    if hit and dt_util.utcnow() - hit[0] < CACHE_TTL:
        return hit[1]
    return None


def _store(coordinator: GridInsightCoordinator, key: Any, value: Any) -> Any:
    coordinator.panel_cache[key] = (dt_util.utcnow(), value)
    return value


def _not_found(connection, msg) -> None:
    connection.send_error(msg["id"], "not_found", "GridInsight ist nicht eingerichtet")


# ---------------------------------------------------------------------------
# Einträge
# ---------------------------------------------------------------------------

@websocket_api.websocket_command({vol.Required("type"): "gridinsight/entries"})
@callback
def ws_entries(hass: HomeAssistant, connection, msg) -> None:
    entries = [
        {"entry_id": e.entry_id, "title": e.title}
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.state is ConfigEntryState.LOADED
    ]
    connection.send_result(msg["id"], {"entries": entries})


# ---------------------------------------------------------------------------
# Übersicht (Momentaufnahme)
# ---------------------------------------------------------------------------

def overview(coordinator: GridInsightCoordinator) -> dict[str, Any]:
    d = coordinator.data or coordinator._snapshot()
    db = coordinator.db
    local: datetime = d["now"]
    out: dict[str, Any] = {
        "entry_id": coordinator.config_entry.entry_id,
        "title": coordinator.config_entry.title,
        "now": local.isoformat(),
        "contract": _contract(db, d.get("contract"), "supply"),
        "feed_in_contract": _contract(db, d.get("feed_in_contract"), "feed_in"),
        "contracts": [_contract(db, c, "supply") for c in sorted(coordinator.supply_contracts, key=lambda c: c.start)],
        "feed_in_contracts": [
            _contract(db, c, "feed_in") for c in sorted(coordinator.feed_in_contracts, key=lambda c: c.start)
        ],
        "power_kw": _r(d.get("power_kw"), 3),
        "has_export": bool(coordinator.opts.get(CONF_EXPORT_SENSOR)),
    }

    price = d.get("supply")
    if price is not None:
        out["price"] = {
            "total": _r(price.gross(price.total)),
            "energy": _r(price.gross(price.energy_total)),
            "parts": _price_parts(price),
            "net": {k: _r(v) for k, v in price.components().items()},
            "vat_rate": price.vat_rate,
            "energy_band": price.energy_band,
            "grid_band": price.grid_band,
            "estimated": price.estimated,
            "spot": _r(price.spot),
        }
    else:
        out["price"] = None
        out["price_error"] = d.get("supply_error")

    out["products"] = products_now(coordinator, local)

    fc = d["fixed"]
    out["fixed"] = {
        "total_gross": round(fc.total_gross, 2),
        "vat_rate": fc.vat_rate,
        "components": {k: round(v * (1 + fc.vat_rate), 2) for k, v in fc.components().items() if v},
    }
    out["periods"] = {
        period: {
            "start": info["start"].isoformat(),
            "kwh": round(info["kwh"], 3),
            "variable": round(info["variable_gross"], 2),
            "fixed": round(info["fixed_gross"], 2),
            "total": round(info["total_gross"], 2),
        }
        for period, info in d["periods"].items()
    }
    if price is not None and d.get("power_kw") is not None:
        out["cost_per_hour"] = round(max(d["power_kw"], 0.0) * price.gross(price.total) / 100, 4)

    fp = d.get("feed_in")
    if "feed_in_periods" in d:
        out["feed_in_periods"] = {
            p: {"kwh": round(v["kwh"], 3), "revenue": round(v["revenue"], 2)} for p, v in d["feed_in_periods"].items()
        }
        out["feed_in"] = None
        if fp is not None:
            product = db.feed_in_products().get(fp.product, {})
            version = db.version_at(product.get("versions", []), local.date()) or {}
            out["feed_in"] = {
                "price": _r(fp.price),
                "product": fp.product,
                "name": fp.product_name,
                "tier": fp.tier,
                "tier_label": fp.tier_label,
                "tiers": version.get("tiers"),
                "year_kwh": round(coordinator.export_year_kwh(local), 1),
                "condition_ok": fp.condition_ok,
                "note": fp.note,
                "estimated": fp.estimated,
                "index_month": fp.index_month,
            }
        else:
            out["feed_in_error"] = d.get("feed_in_error")
    return out


def products_now(coordinator: GridInsightCoordinator, local: datetime) -> list[dict[str, Any]]:
    """Alle Lieferprodukte mit heutigen Preisen (für die Tarifmodell-Karten).

    Öko+ wie im aktuellen Vertrag, damit die Preise vergleichbar sind.
    """
    db = coordinator.db
    current = active_contract(coordinator.supply_contracts, local.date())
    oeko = bool(current and current.oeko_plus)
    day0 = datetime.combine(local.date(), time.min, TZ)
    out = []
    for key, pdef in db.supply_products().items():
        contracts = [Contract(date(2000, 1, 1), key, oeko)]
        pv = db.version_at(pdef.get("versions", []), local.date()) or {}
        item: dict[str, Any] = {
            "product": key, "name": pdef.get("name", key), "type": pdef.get("type"),
            "current": bool(current and current.product == key), "oeko_plus": oeko,
            "base_fee_year": _r(float(pv["base_fee_year"]) * (1 + db.vat_rate(local.date())), 2) if "base_fee_year" in pv else None,
            "available": bool(pv),
        }
        try:
            price = supply_price(db, local, contracts, coordinator.settings, coordinator.market)
            item.update(energy=_r(price.gross(price.energy_total)), total=_r(price.gross(price.total)),
                        estimated=price.estimated)
        except PriceUnavailable as err:
            item.update(energy=None, total=None, error=str(err))
        profile = []
        for hour in range(24):
            t = (day0.astimezone(dt_util.UTC) + timedelta(hours=hour, minutes=30)).astimezone(TZ)
            try:
                p = supply_price(db, t, contracts, coordinator.settings, coordinator.market)
                profile.append(_r(p.gross(p.total), 3))
            except PriceUnavailable:
                profile.append(None)
        item["profile"] = profile
        out.append(item)
    return out


@websocket_api.websocket_command({vol.Required("type"): "gridinsight/overview", vol.Optional("entry_id"): str})
@callback
def ws_overview(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    connection.send_result(msg["id"], overview(coordinator))


# ---------------------------------------------------------------------------
# Preisverlauf heute + morgen (1/4 h)
# ---------------------------------------------------------------------------

def price_curve(coordinator: GridInsightCoordinator, day: date, days: int = 2) -> dict[str, Any]:
    db = coordinator.db
    start = datetime.combine(day, time.min, TZ)
    end = datetime.combine(day + timedelta(days=days), time.min, TZ)
    points = []
    t = start
    while t < end:
        point: dict[str, Any] = {"t": t.isoformat()}
        try:
            price = supply_price(db, t, coordinator.supply_contracts, coordinator.settings, coordinator.market)
            point.update(
                total=_r(price.gross(price.total)), parts=_price_parts(price),
                band=price.energy_band, grid_band=price.grid_band,
            )
        except PriceUnavailable:
            point["total"] = None
        points.append(point)
        # Sommerzeit-Umstellung: in UTC weiterzählen
        t = (t.astimezone(dt_util.UTC) + timedelta(minutes=15)).astimezone(TZ)

    feed = []
    if coordinator.feed_in_contracts:
        year_kwh = coordinator.export_year_kwh(dt_util.now().astimezone(TZ))
        for p in points[:: 4]:
            when = datetime.fromisoformat(p["t"])
            try:
                fp = feed_in_price(db, when, coordinator.feed_in_contracts, coordinator.supply_contracts,
                                   coordinator.market, year_kwh)
                feed.append({"t": p["t"], "price": _r(fp.price)})
            except PriceUnavailable:
                feed.append({"t": p["t"], "price": None})
    return {"start": start.isoformat(), "end": end.isoformat(), "step_minutes": 15, "points": points,
            "feed_in": feed, "now": dt_util.now().astimezone(TZ).isoformat()}


@websocket_api.websocket_command(
    {vol.Required("type"): "gridinsight/price_curve", vol.Optional("entry_id"): str, vol.Optional("date"): str}
)
@callback
def ws_price_curve(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    day = date.fromisoformat(msg["date"]) if msg.get("date") else dt_util.now().astimezone(TZ).date()
    connection.send_result(msg["id"], price_curve(coordinator, day))


# ---------------------------------------------------------------------------
# Monatsübersicht und Tarifvergleich (aus der Langzeitstatistik)
# ---------------------------------------------------------------------------

def _month_start(d: date) -> date:
    return d.replace(day=1)


def _add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def _split_invoice(invoice) -> dict[str, float]:
    """Brutto € je Kategorie: Arbeitspreise je Gruppe, Grundpreise extra.
    Stromkostenzuschüsse (umsatzsteuerfrei, negativ) unter "zuschuss"."""
    vat = 1 + invoice.vat_rate
    out = {"energie": 0.0, "netz": 0.0, "abgaben": 0.0, "grundpreise": 0.0, "zuschuss": 0.0}
    for line in invoice.lines:
        if line.group == "Zuschuss":
            out["zuschuss"] += line.net
        elif line.unit != "kWh":
            out["grundpreise"] += line.net * vat
        else:
            out[{"Energie": "energie", "Netz": "netz", "Abgaben": "abgaben"}[line.group]] += line.net * vat
    return {k: round(v, 2) for k, v in out.items()}


def _uses_spot(coordinator: GridInsightCoordinator, products: list[str] | None = None) -> bool:
    db = coordinator.db
    names = [c.product for c in coordinator.supply_contracts] + (products or [])
    if any(db.supply_products().get(p, {}).get("type") == "spot" for p in names):
        return True
    return any(db.feed_in_products().get(c.product, {}).get("type") == "spot" for c in coordinator.feed_in_contracts)


async def _history(hass, coordinator: GridInsightCoordinator, start: datetime, end: datetime):
    entities = {"import": coordinator.opts.get(CONF_IMPORT_SENSOR), "export": coordinator.opts.get(CONF_EXPORT_SENSOR)}
    rows, notes = await async_read_statistics(hass, entities, start, end, "hour")
    return rows, notes


async def months(hass: HomeAssistant, coordinator: GridInsightCoordinator, count: int) -> dict[str, Any]:
    key = ("months", count)
    if (hit := _cached(coordinator, key)) is not None:
        return hit
    now = dt_util.now().astimezone(TZ)
    first = _add_months(_month_start(now.date()), -(count - 1))
    year_start = datetime(first.year, 1, 1, tzinfo=TZ)
    rows, notes = await _history(hass, coordinator, year_start, now)
    market, spot_notes = await coordinator.history_market(first, now.date(), _uses_spot(coordinator))
    hourly = HourlyMarket(market)

    def compute() -> list[dict[str, Any]]:
        result = []
        exports_all = sorted(rows["export"])
        for i in range(count):
            m0 = _add_months(first, i)
            m1 = _add_months(first, i + 1)
            s = datetime.combine(m0, time.min, TZ)
            e = min(datetime.combine(m1, time.min, TZ), now)
            imp = [(t, k) for t, k in rows["import"] if s <= t < e]
            exp = [(t, k) for t, k in exports_all if s <= t < e]
            ytd = sum(k for t, k in exports_all if t.year == m0.year and t < s)
            inv = calculate_period(
                coordinator.db, s, e, imp, coordinator.supply_contracts, coordinator.settings, hourly,
                exp, coordinator.feed_in_contracts if coordinator.opts.get(CONF_EXPORT_SENSOR) else [], ytd,
            )
            parts = _split_invoice(inv)
            total = round(sum(parts.values()), 2)
            result.append({
                "month": f"{m0.year:04d}-{m0.month:02d}",
                "partial": e < datetime.combine(m1, time.min, TZ),
                # gemessene Mengen, auch wenn für den Monat kein Tarif hinterlegt ist
                "import_kwh": round(sum(k for _, k in imp), 1),
                "export_kwh": round(sum(k for _, k in exp), 1),
                "costs": parts,
                "total": total,
                "avg_ct": round(total / inv.import_kwh * 100, 2) if inv.import_kwh >= 1 else None,
                "revenue": round(inv.feed_in_net, 2),
                "warnings": inv.warnings,
            })
        return result

    data = await hass.async_add_executor_job(compute)
    result = {"months": data, "notes": notes + spot_notes}
    return result if spot_notes else _store(coordinator, key, result)


@websocket_api.websocket_command(
    {vol.Required("type"): "gridinsight/months", vol.Optional("entry_id"): str,
     vol.Optional("count", default=12): vol.All(int, vol.Range(min=1, max=120))}
)
@websocket_api.async_response
async def ws_months(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    connection.send_result(msg["id"], await months(hass, coordinator, msg["count"]))


def default_compare_start(coordinator: GridInsightCoordinator, today: date) -> date:
    """Letzte 12 Monate, aber nicht vor dem Tag, ab dem alle Produkte mit festen
    Preisen bepreist sind (sonst wäre der Vergleich zur Hälfte geschätzt)."""
    start = _add_months(_month_start(today), -11)
    for pdef in coordinator.db.supply_products().values():
        if pdef.get("type") in ("fixed", "time_window") and pdef.get("compare", True):
            firsts = [date.fromisoformat(str(v["from"])) for v in pdef.get("versions", [])]
            if firsts:
                start = max(start, min(firsts))
    return start


async def compare(hass: HomeAssistant, coordinator: GridInsightCoordinator, von: date, bis: date) -> dict[str, Any]:
    key = ("compare", von.isoformat(), bis.isoformat())
    if (hit := _cached(coordinator, key)) is not None:
        return hit
    db = coordinator.db
    now = dt_util.now().astimezone(TZ)
    start = datetime.combine(von, time.min, TZ)
    end = min(datetime.combine(bis + timedelta(days=1), time.min, TZ), now)
    rows, notes = await _history(hass, coordinator, start, end)
    # nur Produkte, die man heute abschließen bzw. vergleichen kann
    products = [p for p, pdef in db.supply_products().items() if pdef.get("compare", True)]
    market, spot_notes = await coordinator.history_market(von, end.date(), _uses_spot(coordinator, products))
    hourly = HourlyMarket(market)
    current = sorted(coordinator.supply_contracts, key=lambda c: c.start)
    oeko = bool(current and current[-1].oeko_plus)

    def run(contracts: list[Contract]) -> dict[str, Any]:
        inv = calculate_period(db, start, end, rows["import"], contracts, coordinator.settings, hourly)
        parts = _split_invoice(inv)
        total = sum(parts.values())
        # kWh ohne Energiepreis (z. B. Tarif damals noch nicht verfügbar): mit
        # dem Durchschnitt der bepreisten Menge hochrechnen und kennzeichnen
        missing = inv.energy_missing_kwh
        priced = inv.import_kwh - missing
        estimated = 0.0
        if missing and priced > 0:
            estimated = parts["energie"] / priced * missing
            total += estimated
        return {
            "costs": parts,
            "total": round(total, 2),
            "estimated_eur": round(estimated, 2),
            "missing_kwh": round(missing, 1),
            "import_kwh": round(inv.import_kwh, 1),
            "avg_ct": round(total / inv.import_kwh * 100, 2) if inv.import_kwh >= 1 else None,
            "complete": missing == 0 or priced <= 0,
            "unusable": missing > 0 and priced <= 0,
        }

    def compute() -> list[dict[str, Any]]:
        out = [{"product": "_current", "name": "Ihr Vertrag", "current": True, "oeko_plus": oeko, **run(current)}]
        for product in products:
            pdef = db.supply_products()[product]
            res = run([Contract(von, product, oeko)])
            out.append({"product": product, "name": pdef.get("name", product), "type": pdef.get("type"),
                        "current": bool(current and current[-1].product == product), "oeko_plus": oeko, **res})
        return out

    results = await hass.async_add_executor_job(compute)
    import_kwh = sum(k for _, k in rows["import"])
    result = {
        "von": von.isoformat(), "bis": (end - timedelta(seconds=1)).date().isoformat(),
        "import_kwh": round(import_kwh, 1), "results": results, "notes": notes + spot_notes,
    }
    # unvollständige Spotpreise nicht merken -> nächster Aufruf versucht es erneut
    return result if spot_notes else _store(coordinator, key, result)


@websocket_api.websocket_command(
    {vol.Required("type"): "gridinsight/compare", vol.Optional("entry_id"): str,
     vol.Optional("von"): str, vol.Optional("bis"): str}
)
@websocket_api.async_response
async def ws_compare(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    try:
        today = dt_util.now().astimezone(TZ).date()
        bis = date.fromisoformat(msg["bis"]) if msg.get("bis") else today
        von = date.fromisoformat(msg["von"]) if msg.get("von") else default_compare_start(coordinator, today)
    except ValueError:
        connection.send_error(msg["id"], "invalid_format", "Datum im Format JJJJ-MM-TT")
        return
    if bis < von or (bis - von).days > 400:
        connection.send_error(msg["id"], "invalid_range", "Zeitraum ungültig (max. 400 Tage)")
        return
    connection.send_result(msg["id"], await compare(hass, coordinator, von, bis))


# ---------------------------------------------------------------------------
# Erfasste Rechnungen
# ---------------------------------------------------------------------------

async def invoices(hass: HomeAssistant, coordinator: GridInsightCoordinator) -> dict[str, Any]:
    """Alle erfassten Rechnungen mit Vergleich (Zähler / Rechnungsmengen)."""
    items = list(coordinator.invoices)
    key = ("invoices", json.dumps(items, sort_keys=True))
    if (hit := _cached(coordinator, key)) is not None:
        return hit
    if not items:
        return {"rechnungen": [], "notes": []}
    now = dt_util.now().astimezone(TZ)
    bounds = [period_bounds(i) for i in items]
    start = min(b[0] for b in bounds)
    end = min(max(b[1] for b in bounds), now)
    # Einspeisung ab Jahresbeginn (Mengenstaffel)
    year_start = datetime(start.year, 1, 1, tzinfo=TZ)
    rows, notes = await _history(hass, coordinator, year_start, end) if end > start else ({"import": [], "export": []}, [])
    market, spot_notes = await coordinator.history_market(start.date(), max(start.date(), end.date()), _uses_spot(coordinator))
    hourly = HourlyMarket(market)

    def compute() -> list[dict[str, Any]]:
        out = []
        exports_all = sorted(rows["export"])
        for inv, (s, _) in zip(items, bounds):
            before = sum(k for t, k in exports_all if t.year == s.year and t < s)
            res = compare_invoice(
                coordinator.db, inv, rows["import"], rows["export"], coordinator.supply_contracts,
                coordinator.feed_in_contracts, coordinator.settings, hourly, before,
            )
            kind = "supply" if inv["art"] == "bezug" else "feed_in"
            contracts = coordinator.supply_contracts if kind == "supply" else coordinator.feed_in_contracts
            tarife = [] if inv["art"] == "messentgelt" else _tariffs_in(
                coordinator.db, list(contracts), date.fromisoformat(inv["von"]), date.fromisoformat(inv["bis"]), kind)
            out.append({**inv, "tarife": tarife, "vergleich": res})
        out.sort(key=lambda i: (i["von"], i["art"]), reverse=True)
        return out

    data = await hass.async_add_executor_job(compute)
    result = {"rechnungen": data, "notes": notes + spot_notes}
    return result if spot_notes else _store(coordinator, key, result)


async def consumption(hass: HomeAssistant, coordinator: GridInsightCoordinator) -> dict[str, Any]:
    """Bezug und Einspeisung je Monat aus der gesamten Langzeitstatistik (ohne Preise)."""
    now = dt_util.now().astimezone(TZ)
    key = ("consumption", now.strftime("%Y-%m-%d %H"))
    if (hit := _cached(coordinator, key)) is not None:
        return hit
    rows, notes = await _history(hass, coordinator, datetime(now.year - 10, 1, 1, tzinfo=TZ), now)
    months: dict[str, dict[str, float]] = {}
    for kind in ("import", "export"):
        for t, k in rows[kind]:
            m = months.setdefault(f"{t.year:04d}-{t.month:02d}", {"import_kwh": 0.0, "export_kwh": 0.0, "hours": 0})
            m[f"{kind}_kwh"] += k
            if kind == "import":
                m["hours"] += 1
    current = f"{now.year:04d}-{now.month:02d}"
    data = [
        {"month": key_, "import_kwh": round(v["import_kwh"], 1), "export_kwh": round(v["export_kwh"], 1),
         "hours": v["hours"], "partial": key_ == current}
        for key_, v in sorted(months.items())
    ]
    return _store(coordinator, key, {"months": data, "has_export": bool(coordinator.opts.get(CONF_EXPORT_SENSOR)), "notes": notes})


@websocket_api.websocket_command({vol.Required("type"): "gridinsight/consumption", vol.Optional("entry_id"): str})
@websocket_api.async_response
async def ws_consumption(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    connection.send_result(msg["id"], await consumption(hass, coordinator))


@websocket_api.websocket_command({vol.Required("type"): "gridinsight/invoices", vol.Optional("entry_id"): str})
@websocket_api.async_response
async def ws_invoices(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    connection.send_result(msg["id"], await invoices(hass, coordinator))


@websocket_api.websocket_command(
    {vol.Required("type"): "gridinsight/invoice/save", vol.Optional("entry_id"): str, vol.Required("rechnung"): dict}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_invoice_save(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    try:
        invoice = await coordinator.async_save_invoice(msg["rechnung"])
    except InvoiceError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    connection.send_result(msg["id"], {"rechnung": invoice})


@websocket_api.websocket_command(
    {vol.Required("type"): "gridinsight/invoice/delete", vol.Optional("entry_id"): str, vol.Required("rechnung_id"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_invoice_delete(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    if not await coordinator.async_delete_invoice(msg["rechnung_id"]):
        connection.send_error(msg["id"], "not_found", "Rechnung nicht gefunden")
        return
    connection.send_result(msg["id"], {"geloescht": msg["rechnung_id"]})


# ---------------------------------------------------------------------------
# Eigene Preisänderungen
# ---------------------------------------------------------------------------

def prices(coordinator: GridInsightCoordinator) -> dict[str, Any]:
    """Erfasste Preisänderungen und die Tarife, deren Preise sich ändern lassen."""
    today = dt_util.now().astimezone(TZ).date()
    in_use = {("supply", c.product) for c in coordinator.supply_contracts} | {("feed_in", c.product) for c in coordinator.feed_in_contracts}
    products = []
    for kind in ("supply", "feed_in"):
        for key, pdef in editable_products(coordinator.db, kind).items():
            versions = pdef.get("versions", [])
            current = coordinator.db.version_at(versions, today) or (versions[-1] if versions else {})
            adj = (current.get("adjustments") or [{}])[0] if current.get("adjustments") else {}
            products.append({
                "art": kind, "product": key, "name": pdef.get("name", key), "in_use": (kind, key) in in_use,
                "user": bool(pdef.get("user")),
                "has_night": bool(pdef.get("day_window")) if kind == "supply" else False,
                "current": {
                    "from": str(current.get("from", "")),
                    "energy": current.get("energy" if kind == "supply" else "price"),
                    "energy_night": current.get("energy_night"),
                    "base_fee_year": current.get("base_fee_year"),
                    "rabatt": adj.get("value"), "rabatt_night": adj.get("value_night"),
                    "rabatt_until": str(adj["until"]) if adj.get("until") else None,
                    "tiers": bool(current.get("tiers")),
                },
                "versions": [str(v["from"]) for v in versions],
            })
    products.sort(key=lambda p: (not p["in_use"], p["art"] != "supply", p["name"]))
    names = {(p["art"], p["product"]): p["name"] for p in products}
    items = [{**e, "name": names.get((e["art"], e["product"]), e["product"])} for e in coordinator.prices]
    tarife = [{**t, "in_use": coordinator.tariff_in_use(t["id"])} for t in coordinator.tariffs]
    return {"preise": sorted(items, key=lambda e: e["from"], reverse=True), "produkte": products, "tarife": tarife}


@websocket_api.websocket_command({vol.Required("type"): "gridinsight/prices", vol.Optional("entry_id"): str})
@websocket_api.callback
def ws_prices(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    connection.send_result(msg["id"], prices(coordinator))


@websocket_api.websocket_command(
    {vol.Required("type"): "gridinsight/price/save", vol.Optional("entry_id"): str, vol.Required("preis"): dict}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_price_save(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    try:
        entry = await coordinator.async_save_price(msg["preis"])
    except PriceError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    connection.send_result(msg["id"], {"preis": entry})


@websocket_api.websocket_command(
    {vol.Required("type"): "gridinsight/price/delete", vol.Optional("entry_id"): str, vol.Required("preis_id"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_price_delete(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    if not await coordinator.async_delete_price(msg["preis_id"]):
        connection.send_error(msg["id"], "not_found", "Preisänderung nicht gefunden")
        return
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "gridinsight/tariff/save",
        vol.Optional("entry_id"): str,
        vol.Required("tarif"): dict,
        vol.Optional("vertrag_ab"): vol.Any(str, None),
        vol.Optional("oeko_plus", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_tariff_save(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    try:
        tariff = await coordinator.async_save_tariff(msg["tarif"], msg.get("vertrag_ab") or None, msg["oeko_plus"])
    except PriceError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    connection.send_result(msg["id"], {"tarif": tariff, "reload": bool(msg.get("vertrag_ab"))})


@websocket_api.websocket_command(
    {vol.Required("type"): "gridinsight/tariff/delete", vol.Optional("entry_id"): str, vol.Required("tarif_id"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_tariff_delete(hass: HomeAssistant, connection, msg) -> None:
    coordinator = _coordinator(hass, msg.get("entry_id"))
    if coordinator is None:
        _not_found(connection, msg)
        return
    try:
        deleted = await coordinator.async_delete_tariff(msg["tarif_id"])
    except PriceError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    if not deleted:
        connection.send_error(msg["id"], "not_found", "Tarif nicht gefunden")
        return
    connection.send_result(msg["id"], {})
