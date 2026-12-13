"""Eigene Preisänderungen: neue Preise eines Tarifs ab einem Stichtag.

Eine Preisänderung übernimmt die bisher gültige Version des Produkts und
überschreibt nur die eingegebenen Werte.  Gespeichert wird lokal im
Home-Assistant-Speicher; die Tarifdatenbank bekommt die Version zusätzlich.
"""

from __future__ import annotations

import copy
import uuid
from datetime import date, timedelta
from typing import Any

try:
    from .tariff import TariffDB, _to_date
except ImportError:  # pragma: no cover - Tests ohne Paket
    from tariff import TariffDB, _to_date

KINDS = ("supply", "feed_in")
# Produktarten mit festen Preisen, die sich hier ändern lassen
EDITABLE = {"supply": ("fixed", "time_window"), "feed_in": ("fixed",)}
SECTION = {"supply": "supply_products", "feed_in": "feed_in_products"}


class PriceError(ValueError):
    """Ungültige Eingabe; Text wird im Formular angezeigt."""


def _num(value: Any, label: str, *, negative: bool = False) -> float | None:
    if value is None or value == "":
        return None
    try:
        out = float(str(value).replace(",", ".").replace("−", "-").strip())
    except ValueError as err:
        raise PriceError(f"{label}: keine Zahl") from err
    if out < 0 and not negative:
        raise PriceError(f"{label}: darf nicht negativ sein")
    if abs(out) > 1000:
        raise PriceError(f"{label}: Wert unplausibel")
    return out


def _date(value: Any, label: str, *, required: bool = True) -> date | None:
    if value in (None, ""):
        if required:
            raise PriceError(f"{label} fehlt")
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError as err:
        raise PriceError(f"{label}: Datum im Format JJJJ-MM-TT") from err


def editable_products(db: TariffDB, kind: str) -> dict[str, dict]:
    products = db.data.get(SECTION[kind], {})
    return {k: p for k, p in products.items() if p.get("type") in EDITABLE[kind]}


def normalize(data: dict[str, Any], db: TariffDB) -> dict[str, Any]:
    kind = str(data.get("art") or "")
    if kind not in KINDS:
        raise PriceError("Art muss Bezug oder Einspeisung sein")
    product = str(data.get("product") or "")
    pdef = editable_products(db, kind).get(product)
    if pdef is None:
        raise PriceError("Für diesen Tarif lassen sich hier keine Preise ändern")
    von = _date(data.get("from"), "Gültig ab")
    out: dict[str, Any] = {
        "id": str(data.get("id") or uuid.uuid4().hex),
        "art": kind,
        "product": product,
        "from": von.isoformat(),
        "bezeichnung": str(data.get("bezeichnung") or "").strip()[:80],
        "energy": _num(data.get("energy"), "Arbeitspreis"),
        "energy_night": _num(data.get("energy_night"), "Nachtstrom") if kind == "supply" else None,
        "base_fee_year": _num(data.get("base_fee_year"), "Grundpreis") if kind == "supply" else None,
        "rabatt": _num(data.get("rabatt"), "Rabatt/Bonus", negative=True),
        "rabatt_night": _num(data.get("rabatt_night"), "Rabatt Nacht", negative=True) if kind == "supply" else None,
        "rabatt_until": None,
    }
    until = _date(data.get("rabatt_until"), "Rabatt bis", required=False)
    if until is not None:
        if until < von:
            raise PriceError("Rabatt bis: liegt vor „Gültig ab“")
        out["rabatt_until"] = until.isoformat()
    if out["energy_night"] is not None and not pdef.get("day_window"):
        raise PriceError("Dieser Tarif hat keinen eigenen Nachtstrompreis")
    if all(out[k] is None for k in ("energy", "energy_night", "base_fee_year", "rabatt")):
        raise PriceError("Bitte mindestens einen Preis eingeben")
    return out


def apply(data: dict, entries: list[dict[str, Any]]) -> dict:
    """Preisänderungen (nach Stichtag sortiert) in die Tarifdaten einarbeiten."""
    out = copy.deepcopy(data)
    for entry in sorted(entries, key=lambda e: e["from"]):
        product = out.get(SECTION.get(entry.get("art"), ""), {}).get(entry.get("product"))
        if product is None:
            continue
        versions = product.setdefault("versions", [])
        start = date.fromisoformat(entry["from"])
        prev = TariffDB.version_at(versions, start - timedelta(days=1)) or {}
        version = copy.deepcopy(prev)
        version["from"] = start
        version["user"] = entry.get("bezeichnung") or "eigene Preisänderung"
        if entry["art"] == "feed_in":
            if entry.get("energy") is not None:
                version.pop("tiers", None)
                version["price"] = entry["energy"]
        else:
            for key in ("energy", "energy_night", "base_fee_year"):
                if entry.get(key) is not None:
                    version[key] = entry[key]
        if entry.get("rabatt") is not None:
            adj: dict[str, Any] = {"name": "Bonus" if entry["art"] == "feed_in" else "Rabatt", "value": entry["rabatt"]}
            if entry.get("rabatt_night") is not None:
                adj["value_night"] = entry["rabatt_night"]
            if entry.get("rabatt_until"):
                adj["until"] = date.fromisoformat(entry["rabatt_until"])
            version["adjustments"] = [adj] if entry["rabatt"] else []
        else:
            # zeitlich begrenzte Rabatte der Vorgängerversion laufen weiter
            version["adjustments"] = [
                a for a in version.get("adjustments", [])
                if a.get("until") is None or _to_date(a["until"]) >= start
            ]
        kept = [v for v in versions if str(v["from"]) != str(start) and _to_date(v["from"]) != start]
        product["versions"] = sorted(kept + [version], key=lambda v: _to_date(v["from"]))
    return out
