"""Tarif-Engine (anbieterunabhängig; mitgeliefert: VKW-Produkte und Vorarlberg-Netzentgelte).

Bewusst ohne Home-Assistant-Abhängigkeiten, damit dieselbe Rechenlogik im
CLI-Werkzeug (tools/rechnung.py) und in den Tests verwendet werden kann.

Konventionen:
  * Arbeitspreise in ct/kWh netto, Jahrespreise in €/Jahr netto.
  * Alle Zeitfenster gelten in österreichischer Ortszeit (Europe/Vienna).
"""

from __future__ import annotations

import copy
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Iterable, Protocol
from zoneinfo import ZoneInfo

import yaml

TZ = ZoneInfo("Europe/Vienna")
BUILTIN_DATA = Path(__file__).with_name("tariff_data.yaml")


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _to_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _to_time(value: str) -> time:
    hours, minutes = str(value).split(":")
    return time(int(hours), int(minutes))


def to_local(when: datetime) -> datetime:
    if when.tzinfo is None:
        return when.replace(tzinfo=TZ)
    return when.astimezone(TZ)


def month_key(d: date | datetime) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _in_daily_window(t: time, start: time, end: time) -> bool:
    if start <= end:
        return start <= t < end
    return t >= start or t < end  # über Mitternacht


_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def _weekday_set(days: Any) -> set[int]:
    out: set[int] = set()
    for day in days or []:
        out.add(day if isinstance(day, int) else _WEEKDAYS[str(day).lower()[:3]])
    return out


def _merge(base: dict, extra: dict) -> dict:
    """Legt `extra` über `base`.  Versionslisten werden nach Stichtag gemerged."""
    out = copy.deepcopy(base)
    for key, value in (extra or {}).items():
        if value is None:  # leere Abschnitte in der eigenen Datei ignorieren
            continue
        if key == "versions" and isinstance(value, list) and isinstance(out.get(key), list):
            by_from = {str(v["from"]): v for v in out[key]}
            for v in value:
                existing = by_from.get(str(v["from"]))
                by_from[str(v["from"])] = _merge(existing, v) if existing else v
            out[key] = sorted(by_from.values(), key=lambda v: _to_date(v["from"]))
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


# ---------------------------------------------------------------------------
# Datenmodell
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Contract:
    """Ein Vertrag (Produkt) gültig ab einem Stichtag."""

    start: date
    product: str
    oeko_plus: bool = False

    @classmethod
    def from_dict(cls, data: dict) -> "Contract":
        return cls(
            start=_to_date(data["from"]),
            product=data["product"],
            oeko_plus=bool(data.get("oeko_plus", False)),
        )

    def to_dict(self) -> dict:
        return {"from": self.start.isoformat(), "product": self.product, "oeko_plus": self.oeko_plus}


@dataclass
class CustomerSettings:
    grid: str = "vorarlberg_ne7"
    meter: str = "drehstrom"            # drehstrom | wechselstrom
    grid_tariff: str = "et"             # et (Eintarif) | dt (Doppeltarif, bis 31.3.2026)
    smart_meter_15min: bool = True      # 1/4-h-Werte vorhanden (Sommertarif/SNAP)
    feed_in_meter: str = "none"         # Messpreis Einspeisezähler: none|wechselstrom|drehstrom
    days_basis: int = 365               # Aufteilung der Jahrespreise auf Tage
    subsidies: bool = True              # Stromkostenzuschüsse (Hauptwohnsitz) berücksichtigen


class MarketData(Protocol):
    """Quelle für Börsenwerte (in ct/kWh netto)."""

    def spot(self, when: datetime) -> float | None:  # pragma: no cover - Protocol
        ...

    def index(self, kind: str, product: str, month: str) -> float | None:  # pragma: no cover
        ...


class NoMarketData:
    def spot(self, when: datetime) -> float | None:
        return None

    def index(self, kind: str, product: str, month: str) -> float | None:
        return None


@dataclass
class SupplyPrice:
    """Arbeitspreis-Zerlegung für einen Zeitpunkt (ct/kWh netto)."""

    when: datetime
    product: str
    product_name: str
    oeko_plus: bool
    energy: float                 # Energiepreis inkl. Rabatte
    oeko: float                   # Öko+ Aufpreis
    grid_energy: float            # Netznutzungsentgelt Arbeitspreis
    grid_loss: float              # Netzverlustentgelt
    efb: float                    # Erneuerbaren-Förderbeitrag (AP + NVE)
    electricity_tax: float        # Elektrizitätsabgabe
    vat_rate: float
    energy_band: str = "normal"
    grid_band: str = "normal"
    estimated: bool = False
    spot: float | None = None
    energy_missing: str | None = None   # Grund, falls Energiepreis unbekannt (nur mit allow_missing_energy)
    adjustments: tuple[tuple[str, float], ...] = ()   # in `energy` enthaltene Zu-/Abschläge (Name, ct/kWh)
    efb_loss: float = 0.0         # davon in `efb`: Förderbeitrag zum Netzverlustentgelt
    version: str = ""             # Stichtag der Lieferpreis-Version (Rechnungspositionen je Preisstand)

    @property
    def energy_total(self) -> float:
        return self.energy + self.oeko

    @property
    def side_costs(self) -> float:
        return self.grid_energy + self.grid_loss + self.efb + self.electricity_tax

    @property
    def total(self) -> float:
        return self.energy_total + self.side_costs

    def gross(self, value: float) -> float:
        return value * (1 + self.vat_rate)

    def components(self) -> dict[str, float]:
        return {
            "energie": self.energy,
            "oeko_plus": self.oeko,
            "netznutzung": self.grid_energy,
            "netzverlust": self.grid_loss,
            "erneuerbaren_foerderbeitrag": self.efb,
            "elektrizitaetsabgabe": self.electricity_tax,
        }


@dataclass
class FeedInPrice:
    when: datetime
    product: str
    product_name: str
    price: float                  # ct/kWh netto
    estimated: bool = False
    condition_ok: bool = True
    note: str | None = None
    index_month: str | None = None
    tier: int | None = None             # Mengenstaffel: 1, 2, ...
    tier_limit: float | None = None     # kWh/Kalenderjahr, bis zu der diese Stufe gilt
    tier_label: str | None = None


@dataclass
class FixedCosts:
    """Jährliche Fixkosten (€/Jahr netto) zu einem Stichtag."""

    supply_base: float = 0.0
    grid_base: float = 0.0
    efb_base: float = 0.0
    efp: float = 0.0
    metering: float = 0.0
    feed_in_metering: float = 0.0
    vat_rate: float = 0.20

    def components(self) -> dict[str, float]:
        return {
            "grundpreis_energie": self.supply_base,
            "netznutzung_grundpreis": self.grid_base,
            "erneuerbaren_foerderbeitrag_lp": self.efb_base,
            "erneuerbaren_foerderpauschale": self.efp,
            "messentgelt": self.metering,
            "messentgelt_einspeisung": self.feed_in_metering,
        }

    @property
    def total(self) -> float:
        return sum(self.components().values())

    @property
    def total_gross(self) -> float:
        return self.total * (1 + self.vat_rate)


# ---------------------------------------------------------------------------
# Tarifdatenbank
# ---------------------------------------------------------------------------

class TariffDB:
    def __init__(self, data: dict) -> None:
        self.data = data

    @classmethod
    def load(cls, *extra_files: str | Path) -> "TariffDB":
        with open(BUILTIN_DATA, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        for extra in extra_files:
            path = Path(extra)
            if path.is_file():
                with open(path, encoding="utf-8") as fh:
                    data = _merge(data, yaml.safe_load(fh) or {})
        return cls(data)

    # -- Nachschlagen ------------------------------------------------------
    @staticmethod
    def version_at(versions: list[dict], d: date) -> dict | None:
        current = None
        for version in sorted(versions, key=lambda v: _to_date(v["from"])):
            if _to_date(version["from"]) <= d:
                current = version
        return current

    def vat_rate(self, d: date) -> float:
        version = self.version_at(self.data.get("vat", []), d)
        return float(version["rate"]) if version else 0.20

    def window_active(self, name: str, local: datetime) -> bool:
        """Zeitfenster aus `windows`: Monate + Uhrzeit, optional je Wochentag
        (`schedule: [{days: [mon, ...], start, end}, ...]`)."""
        window = self.data.get("windows", {}).get(name)
        if not window:
            return False
        if local.month not in window.get("months", range(1, 13)):
            return False
        if "schedule" in window:
            return any(
                local.weekday() in _weekday_set(rule["days"])
                and _in_daily_window(local.time(), _to_time(rule["start"]), _to_time(rule["end"]))
                for rule in window["schedule"]
            )
        return _in_daily_window(local.time(), _to_time(window["start"]), _to_time(window["end"]))

    def supply_products(self) -> dict[str, dict]:
        return self.data.get("supply_products", {})

    def feed_in_products(self) -> dict[str, dict]:
        return self.data.get("feed_in_products", {})

    def grid(self, key: str) -> dict:
        return self.data["grids"][key]

    def index_value(self, section: str, product: str, month: str) -> float | None:
        value = self.data.get(section, {}).get(product, {}).get("index", {}).get(month)
        return None if value is None else float(value)

    def latest_index_before(self, section: str, product: str, month: str) -> tuple[str, float] | None:
        index = self.data.get(section, {}).get(product, {}).get("index", {})
        candidates = sorted(k for k in index if k < month)
        if not candidates:
            return None
        return candidates[-1], float(index[candidates[-1]])


def active_contract(contracts: Iterable[Contract], d: date) -> Contract | None:
    current = None
    for contract in sorted(contracts, key=lambda c: c.start):
        if contract.start <= d:
            current = contract
    return current


# ---------------------------------------------------------------------------
# Preisberechnung
# ---------------------------------------------------------------------------

class PriceUnavailable(Exception):
    """Für den Zeitpunkt fehlen Tarif- oder Marktdaten."""


def _double_tariff(gv: dict, settings: CustomerSettings, d: date) -> dict | None:
    """Doppeltarif-Abschnitt, falls der Kunde ihn hat und er am Tag d gilt."""
    dt = gv.get("double_tariff")
    if settings.grid_tariff == "dt" and dt and ("until" not in dt or d <= _to_date(dt["until"])):
        return dt
    return None


def _is_day(db: TariffDB, spec: dict, local: datetime) -> bool:
    """Tagzeit laut benanntem Fenster (`window`) oder `day_start`/`day_end`."""
    if "window" in spec:
        return db.window_active(spec["window"], local)
    return _in_daily_window(local.time(), _to_time(spec["day_start"]), _to_time(spec["day_end"]))


def _grid_energy_price(db: TariffDB, gv: dict, local: datetime, settings: CustomerSettings) -> tuple[float, str]:
    dt = _double_tariff(gv, settings, local.date())
    if dt:
        if _is_day(db, dt, local):
            return float(dt["day"]), "tag"
        return float(dt["night"]), "nacht"
    snap = gv.get("summer_low")
    if snap and settings.smart_meter_15min and db.window_active(snap["window"], local):
        return float(snap["energy"]), "sommer_niedertarif"
    if gv.get("energy") is None:
        raise PriceUnavailable(f"Netz-Eintarif für {local.date()} nicht hinterlegt (nur Doppeltarif bekannt)")
    return float(gv["energy"]), "normal"


def supply_price(
    db: TariffDB,
    when: datetime,
    contracts: Iterable[Contract],
    settings: CustomerSettings,
    market: MarketData | None = None,
    allow_missing_energy: bool = False,
) -> SupplyPrice:
    """Arbeitspreise für einen Zeitpunkt.

    Mit `allow_missing_energy` wird bei fehlendem Börsenwert trotzdem ein
    Ergebnis geliefert (Energie = 0, `energy_missing` gesetzt), damit Netz und
    Abgaben weiter korrekt gerechnet werden.
    """
    market = market or NoMarketData()
    local = to_local(when)
    d = local.date()
    contract = active_contract(contracts, d)
    if contract is None:
        if not allow_missing_energy:
            raise PriceUnavailable(f"Kein Liefervertrag für {d}")
        # Netz und Abgaben hängen nicht am Lieferanten -> trotzdem rechnen
        contract = Contract(d, "", False)
        product = {"name": "Kein Liefervertrag", "versions": []}
    else:
        product = db.supply_products().get(contract.product)
    if product is None:
        raise PriceUnavailable(f"Unbekanntes Produkt {contract.product}")
    pv = db.version_at(product["versions"], d)

    band = "normal"
    estimated = False
    spot = None
    missing = None
    try:
        if not contract.product:
            raise PriceUnavailable(f"Kein Liefervertrag für {d}")
        if pv is None:
            raise PriceUnavailable(f"{contract.product}: keine Preise für {d}")
        energy, band, spot = _supply_energy(db, product, contract, pv, local, d, settings, market, when)
    except PriceUnavailable as err:
        if not allow_missing_energy:
            raise
        energy, missing = 0.0, str(err)
        pv = pv or {}

    adjustments: tuple[tuple[str, float], ...] = ()
    if not missing:
        adjustments = _adjustment_parts(pv, d, band)
        energy += sum(v for _, v in adjustments)

    oeko = 0.0
    if contract.oeko_plus:
        ov = db.version_at(db.data["options"]["oeko_plus"]["versions"], d)
        oeko = float(ov["surcharge"]) if ov else 0.0

    grid = db.grid(settings.grid)
    gv = db.version_at(grid["versions"], d)
    if gv is None:
        raise PriceUnavailable(f"Keine Netzentgelte für {d}")
    grid_energy, grid_band = _grid_energy_price(db, gv, local, settings)

    return SupplyPrice(
        when=local,
        product=contract.product,
        product_name=product.get("name", contract.product),
        oeko_plus=contract.oeko_plus,
        energy=energy,
        oeko=oeko,
        grid_energy=grid_energy,
        grid_loss=float(gv.get("loss", 0.0)),
        efb=float(gv.get("efb_energy", 0.0)) + float(gv.get("efb_loss", 0.0)),
        electricity_tax=float(gv.get("electricity_tax", 0.0)),
        vat_rate=db.vat_rate(d),
        energy_band=band,
        grid_band=grid_band,
        estimated=estimated,
        spot=spot,
        energy_missing=missing,
        adjustments=adjustments,
        efb_loss=float(gv.get("efb_loss", 0.0)),
        version=str(pv.get("from", "")) if pv else "",
    )


def _supply_energy(db, product, contract, pv, local, d, settings, market, when) -> tuple[float, str, float | None]:
    band, spot = "normal", None
    ptype = product["type"]
    if ptype in ("fixed", "time_window"):
        energy = float(pv["energy"])
        if "energy_night" in pv:
            # Tag-/Nachtstrom nach dem Zählwerk-Fenster des Produkts
            if db.window_active(product["day_window"], local):
                band = "tag"
            else:
                energy, band = float(pv["energy_night"]), "nacht"
        if ptype == "time_window":
            needs_sm = product.get("window_requires_smart_meter", False)
            if (not needs_sm or settings.smart_meter_15min) and db.window_active(product["window"], local):
                energy = float(pv["energy_window"])
                band = "sommertarif"
    elif ptype == "monthly_index":
        month = month_key(d)
        idx = market.index("supply", contract.product, month)
        if idx is None:
            idx = db.index_value("supply_products", contract.product, month)
        if idx is None:
            raise PriceUnavailable(f"{contract.product}: Börsenpreis für {month} unbekannt")
        energy = idx * float(pv.get("profile_factor", 1.0)) + float(pv.get("markup", 0.0))
        spot = idx
    elif ptype == "spot":
        spot = market.spot(when)
        if spot is None:
            raise PriceUnavailable(f"Kein Spotpreis für {local.isoformat()}")
        energy = spot + float(pv.get("markup", 0.0))
    else:
        raise PriceUnavailable(f"Unbekannter Produkttyp {ptype}")
    return energy, band, spot


def _adjustment_parts(pv: dict, d: date, band: str = "") -> tuple[tuple[str, float], ...]:
    """Am Tag d gültige Zu-/Abschläge (Rabatte, Boni) als (Name, ct/kWh).
    `value_night` gilt statt `value` für Nachtstrom."""
    parts = []
    for adj in pv.get("adjustments", []) or []:
        if "until" in adj and d > _to_date(adj["until"]):
            continue
        if "from" in adj and d < _to_date(adj["from"]):
            continue
        value = adj.get("value_night", adj["value"]) if band == "nacht" else adj["value"]
        parts.append((str(adj.get("name", "Rabatt")), float(value)))
    return tuple(parts)


def _adjustments(pv: dict, d: date, band: str = "") -> float:
    """Summe der am Tag d gültigen Zu-/Abschläge in ct/kWh."""
    return sum(v for _, v in _adjustment_parts(pv, d, band))


def _fmt_kwh(value: float) -> str:
    return f"{value:,.0f}".replace(",", ".")


def feed_in_price(
    db: TariffDB,
    when: datetime,
    contracts: Iterable[Contract],
    supply_contracts: Iterable[Contract],
    market: MarketData | None = None,
    year_kwh: float = 0.0,
) -> FeedInPrice:
    """Einspeisevergütung (ct/kWh netto) für die nächste kWh.

    `year_kwh`: im Kalenderjahr bereits eingespeiste Menge – nötig für
    Tarife mit Mengenstaffel (`tiers`).
    """
    market = market or NoMarketData()
    local = to_local(when)
    d = local.date()
    contract = active_contract(contracts, d)
    if contract is None:
        raise PriceUnavailable(f"Kein Einspeisevertrag für {d}")
    product = db.feed_in_products().get(contract.product)
    if product is None:
        raise PriceUnavailable(f"Unbekanntes Einspeiseprodukt {contract.product}")
    pv = db.version_at(product["versions"], d)
    if pv is None:
        raise PriceUnavailable(f"{contract.product}: keine Preise für {d}")

    estimated = False
    index_month = None
    note = None
    tier = tier_limit = tier_label = None
    ptype = product["type"]
    if ptype == "fixed" and pv.get("tiers"):
        lower = 0.0
        for n, step in enumerate(pv["tiers"], start=1):
            limit = step.get("up_to")
            if limit is None or year_kwh < float(limit):
                price = float(step["price"])
                tier, tier_limit = n, (float(limit) if limit is not None else None)
                tier_label = (
                    f"Stufe {n} (bis {_fmt_kwh(tier_limit)} kWh/Jahr)"
                    if tier_limit is not None
                    else f"Stufe {n} (über {_fmt_kwh(lower)} kWh/Jahr)"
                )
                break
            lower = float(limit)
    elif ptype == "fixed":
        price = float(pv["price"])
    elif ptype == "monthly_index":
        month = month_key(d)
        idx = market.index("feed_in", contract.product, month)
        if idx is None:
            idx = db.index_value("feed_in_products", contract.product, month)
        index_month = month
        if idx is None:
            latest = db.latest_index_before("feed_in_products", contract.product, month)
            if latest is None:
                raise PriceUnavailable(f"{contract.product}: Referenzmarktwert für {month} unbekannt")
            index_month, idx = latest
            estimated = True
            note = f"Schätzung: Referenzmarktwert {index_month}, {month} noch nicht veröffentlicht"
        price = idx - float(pv.get("deduction", 0.0))
    elif ptype == "spot":
        spot = market.spot(when)
        if spot is None:
            raise PriceUnavailable(f"Kein Spotpreis für {local.isoformat()}")
        price = spot - float(pv.get("deduction", 0.0))
    else:
        raise PriceUnavailable(f"Unbekannter Produkttyp {ptype}")
    price += _adjustments(pv, d)

    condition_ok = True
    required = product.get("requires_supply_option")
    if required == "oeko_plus":
        sc = active_contract(supply_contracts, d)
        condition_ok = bool(sc and sc.oeko_plus)
        if not condition_ok:
            note = "Bedingung nicht erfüllt: Strombezug ohne Öko+"

    return FeedInPrice(
        when=local,
        product=contract.product,
        product_name=product.get("name", contract.product),
        price=price,
        estimated=estimated,
        condition_ok=condition_ok,
        note=note,
        index_month=index_month,
        tier=tier,
        tier_limit=tier_limit,
        tier_label=tier_label,
    )


def feed_in_split(
    db: TariffDB,
    when: datetime,
    contracts: Iterable[Contract],
    supply_contracts: Iterable[Contract],
    market: MarketData | None,
    kwh: float,
    year_kwh: float = 0.0,
) -> list[tuple[FeedInPrice, float]]:
    """kWh auf die Preise verteilen – überschreitet die Menge eine Staffelgrenze,
    wird sie aufgeteilt (wie auf der Gutschrift: "Stufe 1" / "Stufe 2")."""
    contracts, supply_contracts = list(contracts), list(supply_contracts)
    parts: list[tuple[FeedInPrice, float]] = []
    rest, done = kwh, year_kwh
    while rest > 1e-9:
        fp = feed_in_price(db, when, contracts, supply_contracts, market, done)
        take = rest if fp.tier_limit is None else min(rest, max(fp.tier_limit - done, 0.0))
        if take <= 1e-9:  # Sicherheitsnetz gegen Endlosschleife
            take = rest
        parts.append((fp, take))
        rest -= take
        done += take
    return parts


def fixed_costs(
    db: TariffDB,
    d: date,
    contracts: Iterable[Contract],
    settings: CustomerSettings,
    has_feed_in: bool | Iterable[Contract] = False,
) -> FixedCosts:
    """`has_feed_in`: True/False oder die Einspeiseverträge – dann zählt der
    Einspeisezähler nur, solange am Tag d ein Vertrag läuft."""
    if not isinstance(has_feed_in, bool):
        has_feed_in = active_contract(has_feed_in, d) is not None
    result = FixedCosts(vat_rate=db.vat_rate(d))
    contract = active_contract(contracts, d)
    if contract is not None:
        product = db.supply_products().get(contract.product)
        if product:
            pv = db.version_at(product["versions"], d)
            if pv:
                result.supply_base = float(pv.get("base_fee_year", 0.0))
    gv = db.version_at(db.grid(settings.grid)["versions"], d)
    if gv:
        result.grid_base = float(gv.get("base_fee_year", 0.0))
        result.efb_base = float(gv.get("efb_base_year", 0.0))
        result.efp = float(gv.get("efp_year", 0.0))
        metering = gv.get("metering_month", {})
        dt = _double_tariff(gv, settings, d)
        if dt and "metering_month" in dt:   # Zähler mit Tarifschaltung
            metering = dt["metering_month"]
        result.metering = 12 * float(metering.get(settings.meter, 0.0))
    if has_feed_in:
        result.feed_in_metering = 12 * float(
            db.data.get("feed_in_metering_month", {}).get(settings.feed_in_meter, 0.0)
        )
    return result


def fixed_costs_between(
    db: TariffDB,
    start: datetime,
    end: datetime,
    contracts: Iterable[Contract],
    settings: CustomerSettings,
    has_feed_in: bool | Iterable[Contract] = False,
) -> tuple[dict[str, float], float, float]:
    """Anteilige Fixkosten zwischen zwei Zeitpunkten.

    Rückgabe: (Komponenten netto in €, Summe netto, Summe brutto)
    """
    contracts = list(contracts)
    if not isinstance(has_feed_in, bool):
        has_feed_in = list(has_feed_in)
    start_l, end_l = to_local(start), to_local(end)
    comps: dict[str, float] = defaultdict(float)
    gross = 0.0
    day = start_l.date()
    while day <= end_l.date():
        day_start = datetime.combine(day, time.min, TZ)
        day_end = datetime.combine(day + timedelta(days=1), time.min, TZ)
        overlap = (min(day_end, end_l) - max(day_start, start_l)).total_seconds()
        if overlap > 0:
            frac = overlap / (day_end - day_start).total_seconds() / settings.days_basis
            fc = fixed_costs(db, day, contracts, settings, has_feed_in)
            for key, value in fc.components().items():
                comps[key] += value * frac
            gross += fc.total_gross * frac
        day += timedelta(days=1)
    return dict(comps), sum(comps.values()), gross


# ---------------------------------------------------------------------------
# Abrechnung eines Zeitraums (Rechnungsvergleich)
# ---------------------------------------------------------------------------

def cent(value: float) -> float:
    """Kaufmännisch auf Cent runden (0,005 -> 0,01), robust gegen Float-Fehler."""
    return float(Decimal(repr(round(value, 6))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


@dataclass
class InvoiceLine:
    group: str          # Energie / Netz / Abgaben
    label: str
    quantity: float     # kWh oder Tage
    unit: str
    rate: float | None  # ct/kWh oder €/Jahr
    net: float          # €


@dataclass
class Invoice:
    start: datetime
    end: datetime
    lines: list[InvoiceLine] = field(default_factory=list)
    vat_rate: float = 0.20
    import_kwh: float = 0.0
    export_kwh: float = 0.0
    feed_in_net: float = 0.0
    feed_in_lines: list[InvoiceLine] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    energy_missing_kwh: float = 0.0     # in import_kwh enthalten, aber ohne Energiepreis
    unpriced_kwh: float = 0.0           # ganz ohne Preis (kein Vertrag) – nicht in import_kwh
    vat_combined: bool = False          # eine USt-Zeile für alles (Lieferant = Netzbetreiber)

    # Rechnungslogik wie bei vkw / Vorarlberg Netz: jede Position wird
    # kaufmännisch auf Cent gerundet und zu Gruppen (Energie, Netz, Abgaben)
    # summiert, die USt getrennt für Energie
    # (Lieferant) und Netz + Abgaben (Netzbetreiber) berechnet und gerundet.
    # Nachgeprüft an einer realen Juni-2026-Rechnung (auf den Cent genau).
    # Stromkostenzuschüsse sind umsatzsteuerfrei und werden nach der USt
    # abgezogen.  Bei `vat_combined` (z.B. mbs als Lieferant und
    # Netzbetreiber) gibt es nur eine USt-Zeile.
    VAT_SECTIONS = {"Energie": "Energie", "Netz": "Netz", "Abgaben": "Netz"}
    VAT_FREE = ("Zuschuss",)

    @property
    def groups(self) -> dict[str, float]:
        sums: dict[str, float] = {}
        for line in self.lines:
            sums[line.group] = sums.get(line.group, 0.0) + cent(line.net)
        return {g: round(v, 2) for g, v in sums.items()}

    @property
    def vat_bases(self) -> dict[str, float]:
        bases: dict[str, float] = {}
        for group, value in self.groups.items():
            if group in self.VAT_FREE:
                continue
            section = "Gesamt" if self.vat_combined else self.VAT_SECTIONS.get(group, group)
            bases[section] = round(bases.get(section, 0.0) + value, 2)
        return bases

    @property
    def net(self) -> float:
        return round(sum(self.groups.values()), 2)

    @property
    def vat(self) -> float:
        return round(sum(cent(b * self.vat_rate) for b in self.vat_bases.values()), 2)

    @property
    def gross(self) -> float:
        return round(self.net + self.vat, 2)

    def as_dict(self) -> dict:
        return {
            "von": self.start.isoformat(),
            "bis": self.end.isoformat(),
            "bezug_kwh": round(self.import_kwh, 3),
            "einspeisung_kwh": round(self.export_kwh, 3),
            "positionen": [
                {
                    "gruppe": l.group,
                    "position": l.label,
                    "menge": round(l.quantity, 3),
                    "einheit": l.unit,
                    "preis": None if l.rate is None else round(l.rate, 4),
                    "netto_eur": round(l.net, 2),
                }
                for l in self.lines
            ],
            "gruppen_eur": self.groups,
            "ust_basis_eur": self.vat_bases,
            "netto_eur": round(self.net, 2),
            "ust_eur": round(self.vat, 2),
            "brutto_eur": round(self.gross, 2),
            "einspeiseverguetung_eur": round(self.feed_in_net, 2),
            "einspeisung_positionen": [
                {"position": l.label, "menge": round(l.quantity, 3), "preis": round(l.rate or 0, 4), "netto_eur": round(l.net, 2)}
                for l in self.feed_in_lines
            ],
            "hinweise": self.warnings,
        }


_LABELS = {
    "energie": ("Energie", "Verbrauchspreis Energie"),
    "oeko_plus": ("Energie", "Öko+ Aufpreis"),
    "rabatt": ("Energie", ""),          # Name steht im Band: "<band>|<name>"
    "netznutzung": ("Netz", "Netznutzungsentgelt Arbeitspreis"),
    "netzverlust": ("Netz", "Netzverlustentgelt"),
    "erneuerbaren_foerderbeitrag": ("Abgaben", "Erneuerbaren-Förderbeitrag Netznutzung"),
    "erneuerbaren_foerderbeitrag_nve": ("Abgaben", "Erneuerbaren-Förderbeitrag Netzverlust"),
    "elektrizitaetsabgabe": ("Abgaben", "Elektrizitätsabgabe"),
}
_FIXED_LABELS = {
    "grundpreis_energie": ("Energie", "Grundpreis Energie"),
    "netznutzung_grundpreis": ("Netz", "Netznutzungsentgelt Grundpreis"),
    "messentgelt": ("Netz", "Messentgelt"),
    "erneuerbaren_foerderbeitrag_lp": ("Abgaben", "Erneuerbaren-Förderbeitrag (LP)"),
    "erneuerbaren_foerderpauschale": ("Abgaben", "Erneuerbaren-Förderpauschale"),
    "messentgelt_einspeisung": ("Netz", "Messentgelt Einspeisung"),
}


_DATE_IN_REASON = re.compile(r"\d{4}-\d{2}-\d{2}")


def _supply_version(db: TariffDB, contracts: list[Contract], d: date) -> str:
    contract = active_contract(contracts, d)
    product = db.supply_products().get(contract.product) if contract else None
    pv = db.version_at(product["versions"], d) if product else None
    return str(pv.get("from", "")) if pv else ""


@dataclass
class _SubsidyDay:
    """Energie-Positionen eines Tages (Menge und Preis je Position)."""

    kwh: float = 0.0
    days: float = 1.0
    items: dict = field(default_factory=dict)     # key -> [Menge, Preis ct]

    def add(self, key: tuple, qty: float, rate: float) -> None:
        self.items.setdefault(key, [0.0, rate])[0] += qty


def _subsidy_lines(db: TariffDB, settings: CustomerSettings, days: dict[date, _SubsidyDay]) -> list[InvoiceLine]:
    """Stromkostenzuschüsse (`subsidies` in den Tarifdaten), umsatzsteuerfrei.

    type `fixed`: `rate` ct/kWh auf den ganzen Verbrauch (z.B. Land Vorarlberg).
    type `reference`: Bund (SKZG): Zuschuss = Energiepreis netto (inkl.
    Grundpreis und Rabatten) minus `reference` ct/kWh, höchstens `max`, für
    höchstens `quota_kwh` × Tage/365.  Gerechnet je Abschnitt mit gleichen
    Energiepreisen aus den auf Cent gerundeten Energie-Positionen dieses
    Abschnitts – so wie auf der Rechnung.
    """
    lines: list[InvoiceLine] = []
    for sub in db.data.get("subsidies", []) or []:
        if "grids" in sub and settings.grid not in sub["grids"]:
            continue
        first, last = _to_date(sub["from"]), _to_date(sub["until"])
        active = sorted(d for d in days if first <= d <= last)
        if not active:
            continue
        if sub["type"] == "fixed":
            kwh = sum(days[d].kwh for d in active)
            if kwh:
                rate = float(sub["rate"])
                lines.append(InvoiceLine("Zuschuss", sub["name"], kwh, "kWh", -rate, -kwh * rate / 100))
            continue
        # Abschnitte mit gleichen Preisen (aufeinanderfolgende Tage)
        segments: list[list] = []      # [kWh, Tage, letzter Tag, Positionen, Preise]
        for d in active:
            info = days[d]
            prices = {k[:-1]: k[-1] for k in info.items}     # Position ohne Preis -> Preis
            seg = segments[-1] if segments else None
            if seg and seg[2] == d - timedelta(days=1) and all(seg[4].get(k, v) == v for k, v in prices.items()):
                seg[0] += info.kwh
                seg[1] += info.days
                seg[2] = d
                seg[4].update(prices)
            else:
                seg = [info.kwh, info.days, d, {}, prices]
                segments.append(seg)
            for key, (qty, rate) in info.items.items():
                seg[3].setdefault(key, [0.0, rate])[0] += qty
        for kwh, frac, _, items, _ in segments:
            if not kwh:
                continue
            cost = sum(cent(qty * rate / 100) for qty, rate in items.values())
            # Betrag mit ungerundetem Satz, ausgewiesen mit 4 Nachkommastellen
            rate = min(max(cost / kwh * 100 - float(sub["reference"]), 0.0), float(sub["max"]))
            quota = min(kwh, float(sub["quota_kwh"]) * frac / 365)
            if rate and quota:
                lines.append(InvoiceLine("Zuschuss", sub["name"], quota, "kWh", -round(rate, 4), -quota * rate / 100))
    return lines


def calculate_period(
    db: TariffDB,
    start: datetime,
    end: datetime,
    imports: Iterable[tuple[datetime, float]],
    contracts: Iterable[Contract],
    settings: CustomerSettings,
    market: MarketData | None = None,
    exports: Iterable[tuple[datetime, float]] = (),
    feed_in_contracts: Iterable[Contract] = (),
    export_year_kwh: float = 0.0,
) -> Invoice:
    """Rechnet einen Abrechnungszeitraum nach.

    `imports`/`exports`: (Intervallbeginn, kWh) – z.B. Viertelstunden- oder
    Stundenwerte.  Gleiche Preise werden wie auf einer Rechnung zu einer
    Position zusammengefasst.  `export_year_kwh`: Einspeisung im selben
    Kalenderjahr vor `start` (für Einspeisetarife mit Mengenstaffel).
    """
    contracts = list(contracts)
    feed_in_contracts = list(feed_in_contracts)
    invoice = Invoice(start=to_local(start), end=to_local(end), vat_rate=db.vat_rate(to_local(start).date()))

    # (Komponente, Band, Preis, Preisstand) -> kWh; Lieferpositionen werden wie
    # auf der Rechnung je Preisstand getrennt ausgewiesen und gerundet
    buckets: dict[tuple[str, str, float, str], float] = defaultdict(float)
    missing_kwh: dict[str, float] = defaultdict(float)
    # je Tag: kWh, Energiekosten (€) und Preisschlüssel – für Stromkostenzuschüsse
    sub_days: dict[date, list] = {}
    for when, kwh in imports:
        if not kwh:
            continue
        try:
            price = supply_price(db, when, contracts, settings, market, allow_missing_energy=True)
        except PriceUnavailable as err:
            missing_kwh[str(err)] += kwh
            invoice.unpriced_kwh += kwh
            continue
        invoice.import_kwh += kwh
        if price.energy_missing:
            missing_kwh[price.energy_missing] += kwh
            invoice.energy_missing_kwh += kwh
        if price.product and db.supply_products()[price.product].get("vat_combined"):
            invoice.vat_combined = True
        day_info = sub_days.setdefault(to_local(when).date(), _SubsidyDay())
        day_info.kwh += kwh
        for comp, rate in price.components().items():
            if not rate and comp != "energie":
                continue
            if comp == "energie" and price.energy_missing:
                continue
            band = price.energy_band if comp == "energie" or (comp == "oeko_plus" and price.energy_band in ("tag", "nacht")) else (
                price.grid_band if comp in ("netznutzung", "netzverlust") and price.grid_band in ("tag", "nacht")
                else price.grid_band if comp == "netznutzung" else "")
            if price.product and comp == "energie" and db.supply_products()[price.product]["type"] == "spot":
                # Spotpreise einzeln wären zu viele Positionen -> eine Position, Durchschnittspreis
                buckets[(comp, "spot", -1.0, "")] += kwh * rate / 100
                buckets[(comp, "spot_kwh", -1.0, "")] += kwh
                continue
            if comp == "erneuerbaren_foerderbeitrag" and price.efb_loss:
                # Rechnung: AP und NVE als eigene Positionen
                buckets[("erneuerbaren_foerderbeitrag_nve", band, round(price.efb_loss, 6), "")] += kwh
                rate -= price.efb_loss
            if comp == "energie" and price.adjustments:
                # Rabatte/Boni als eigene Positionen (wie auf der Rechnung)
                for name, value in price.adjustments:
                    buckets[("rabatt", f"{band}|{name}", round(value, 6), price.version)] += kwh
                    day_info.add(("rabatt", band, name, round(value, 6)), kwh, value)
                rate -= sum(v for _, v in price.adjustments)
            version = price.version if comp in ("energie", "oeko_plus") else ""
            buckets[(comp, band, round(rate, 6), version)] += kwh
            if comp in ("energie", "oeko_plus"):
                day_info.add((comp, price.product, band, round(rate, 6)), kwh, rate)
    # gleiche Ursache an vielen Tagen -> eine Meldung mit Zeitraum
    grouped: dict[str, list] = {}
    for reason, kwh in missing_kwh.items():
        m = _DATE_IN_REASON.search(reason)
        key = _DATE_IN_REASON.sub("{d}", reason) if m else reason
        g = grouped.setdefault(key, [None, None, 0.0])
        if m:
            g[0] = min(g[0] or m.group(0), m.group(0))
            g[1] = max(g[1] or m.group(0), m.group(0))
        g[2] += kwh
    for key, (first, last, kwh) in grouped.items():
        when_txt = first if first == last else f"{first} bis {last}"
        reason = key.replace("{d}", when_txt) if first else key
        amount = f"{kwh:.1f}".replace(".", ",")
        invoice.warnings.append(f"{reason} – {amount} kWh ohne Energiepreis gerechnet")

    for (comp, band, rate, _), amount in sorted(
        buckets.items(), key=lambda i: (list(_LABELS).index(i[0][0]), i[0][1], i[0][3], i[0][2])
    ):
        group, label = _LABELS[comp]
        if band == "spot_kwh":
            continue
        if band == "spot":
            kwh = buckets[(comp, "spot_kwh", -1.0, "")]
            invoice.lines.append(InvoiceLine(group, f"{label} (dynamisch, Ø)", kwh, "kWh", amount / kwh * 100 if kwh else 0, amount))
            continue
        if comp == "rabatt":
            band, label = band.split("|", 1)
        suffix = {"sommertarif": " – red. Sommertarif", "sommer_niedertarif": " – Sommer-Niedertarif (SNAP)",
                  "tag": " – Tag", "nacht": " – Nacht"}.get(band, "")
        invoice.lines.append(InvoiceLine(group, label + suffix, amount, "kWh", rate, amount * rate / 100))

    # Fixkosten tageweise, gruppiert nach gleichem Jahrespreis
    fixed_groups: dict[tuple[str, float, str], float] = defaultdict(float)
    day = invoice.start.date()
    start_l, end_l = invoice.start, invoice.end
    while day <= end_l.date():
        day_start = datetime.combine(day, time.min, TZ)
        day_end = datetime.combine(day + timedelta(days=1), time.min, TZ)
        overlap = (min(day_end, end_l) - max(day_start, start_l)).total_seconds()
        if overlap > 0:
            frac_days = overlap / (day_end - day_start).total_seconds()
            fc = fixed_costs(db, day, contracts, settings, feed_in_contracts)
            version = _supply_version(db, contracts, day)
            for key, value in fc.components().items():
                if value:
                    fixed_groups[(key, value, version if key == "grundpreis_energie" else "")] += frac_days
            info = sub_days.setdefault(day, _SubsidyDay())
            info.days = frac_days
            if fc.supply_base:
                info.add(("grundpreis", round(fc.supply_base, 6)), frac_days, fc.supply_base * 100 / settings.days_basis)
        day += timedelta(days=1)
    for (key, per_year, _), days in fixed_groups.items():
        group, label = _FIXED_LABELS[key]
        invoice.lines.append(InvoiceLine(group, label, days, "Tage", per_year, per_year * days / settings.days_basis))

    if settings.subsidies:
        invoice.lines.extend(_subsidy_lines(db, settings, sub_days))

    order = {"Energie": 0, "Netz": 1, "Abgaben": 2, "Zuschuss": 3}
    invoice.lines.sort(key=lambda l: order.get(l.group, 9))

    fi_buckets: dict[tuple[str, float], float] = defaultdict(float)
    fi_spot = [0.0, 0.0]
    ytd, ytd_year = export_year_kwh, to_local(start).year
    for when, kwh in sorted(exports, key=lambda e: e[0]):
        if not kwh or not feed_in_contracts:
            continue
        year = to_local(when).year
        if year != ytd_year:
            ytd, ytd_year = 0.0, year
        try:
            parts = feed_in_split(db, when, feed_in_contracts, contracts, market, kwh, ytd)
        except PriceUnavailable as err:
            if str(err) not in invoice.warnings:
                invoice.warnings.append(str(err))
            continue
        invoice.export_kwh += kwh
        ytd += kwh
        for fp, part in parts:
            if db.feed_in_products()[fp.product]["type"] == "spot":
                fi_spot[0] += part
                fi_spot[1] += part * fp.price / 100
            else:
                label = (
                    fp.product_name
                    + (f" – {fp.tier_label}" if fp.tier_label else "")
                    + (f" {fp.index_month}" if fp.index_month else "")
                    + (" (geschätzt)" if fp.estimated else "")
                )
                fi_buckets[(label, round(fp.price, 6))] += part
            if not fp.condition_ok and fp.note and fp.note not in invoice.warnings:
                invoice.warnings.append(fp.note)
    for (label, rate), kwh in fi_buckets.items():
        invoice.feed_in_lines.append(InvoiceLine("Einspeisung", label, kwh, "kWh", rate, kwh * rate / 100))
    if fi_spot[0]:
        invoice.feed_in_lines.append(
            InvoiceLine("Einspeisung", "Einspeisung dynamisch (Ø)", fi_spot[0], "kWh", fi_spot[1] / fi_spot[0] * 100, fi_spot[1])
        )
    invoice.feed_in_net = sum(l.net for l in invoice.feed_in_lines)
    return invoice
