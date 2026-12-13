"""Eigene Tarife und Preisänderungen, im Panel erfasst.

* **Eigene Tarife**: neue Produkte (Fixpreis, Tag/Nacht, dynamisch nach
  Börsenpreis) – z. B. Angebote anderer Lieferanten zum Vergleich.
* **Preisänderungen**: neue Preise eines Tarifs ab einem Stichtag.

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


TARIFF_TYPES = {"supply": ("fixed", "tagnacht", "spot"), "feed_in": ("fixed", "spot")}
TARIFF_PREFIX = "eigen_"
ALWAYS = date(2000, 1, 1)       # "gilt immer" (auch für alte Monate)
NAME_MAX = 60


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


def normalize_tariff(data: dict[str, Any], existing: list[dict[str, Any]]) -> dict[str, Any]:
    """Eingabe eines eigenen Tarifs prüfen."""
    old = next((t for t in existing if t["id"] == data.get("id")), None) if data.get("id") else None
    kind = str(data.get("art") or "")
    if kind not in KINDS:
        raise PriceError("Art muss Bezug oder Einspeisung sein")
    if old is not None and old["art"] != kind:
        raise PriceError("Die Art eines bestehenden Tarifs lässt sich nicht ändern")
    typ = str(data.get("typ") or "")
    if typ not in TARIFF_TYPES[kind]:
        raise PriceError("Unbekanntes Preismodell")
    name = " ".join(str(data.get("name") or "").split())[:NAME_MAX]
    if not name:
        raise PriceError("Name fehlt")
    if any(t["name"].casefold() == name.casefold() and t["id"] != (old or {}).get("id") for t in existing):
        raise PriceError("Es gibt schon einen eigenen Tarif mit diesem Namen")
    von = _date(data.get("from"), "Gültig ab", required=False) or ALWAYS
    supply = kind == "supply"
    out: dict[str, Any] = {
        "id": old["id"] if old else TARIFF_PREFIX + uuid.uuid4().hex[:10],
        "art": kind,
        "typ": typ,
        "name": name,
        "from": von.isoformat(),
        "energy": _num(data.get("energy"), "Arbeitspreis") if typ != "spot" else None,
        "energy_night": _num(data.get("energy_night"), "Nachtstrom") if typ == "tagnacht" else None,
        "markup": _num(data.get("markup"), "Aufschlag" if supply else "Abschlag", negative=True) if typ == "spot" else None,
        "base_fee_year": _num(data.get("base_fee_year"), "Grundpreis") if supply else None,
        "rabatt": _num(data.get("rabatt"), "Rabatt/Bonus", negative=True),
        "rabatt_night": _num(data.get("rabatt_night"), "Rabatt Nacht", negative=True) if typ == "tagnacht" else None,
        "rabatt_until": None,
    }
    if typ != "spot" and out["energy"] is None:
        raise PriceError("Arbeitspreis fehlt" if supply else "Vergütung fehlt")
    if typ == "tagnacht" and out["energy_night"] is None:
        raise PriceError("Nachtstrompreis fehlt")
    if typ == "spot" and out["markup"] is None:
        out["markup"] = 0.0
    until = _date(data.get("rabatt_until"), "Rabatt bis", required=False)
    if until is not None:
        if out["rabatt"] is None:
            raise PriceError("Rabatt bis: ohne Rabatt nicht nötig")
        if until < von:
            raise PriceError("Rabatt bis: liegt vor „Gültig ab“")
        out["rabatt_until"] = until.isoformat()
    return out


def tariff_product(t: dict[str, Any]) -> dict[str, Any]:
    """Eigenen Tarif in die Produktform der Tarifdatenbank bringen."""
    version: dict[str, Any] = {"from": date.fromisoformat(t["from"])}
    supply = t["art"] == "supply"
    if supply:
        version["base_fee_year"] = t.get("base_fee_year") or 0.0
    if t["typ"] == "spot":
        # Bezug: Börsenpreis + Aufschlag; Einspeisung: Börsenpreis − Abschlag
        version["markup" if supply else "deduction"] = t["markup"]
    elif supply:
        version["energy"] = t["energy"]
        if t["typ"] == "tagnacht":
            version["energy_night"] = t["energy_night"]
    else:
        version["price"] = t["energy"]
    if t.get("rabatt"):
        adj: dict[str, Any] = {"name": "Bonus" if not supply else "Rabatt", "value": t["rabatt"]}
        if t.get("rabatt_night") is not None:
            adj["value_night"] = t["rabatt_night"]
        if t.get("rabatt_until"):
            adj["until"] = date.fromisoformat(t["rabatt_until"])
        version["adjustments"] = [adj]
    product: dict[str, Any] = {"name": t["name"], "type": "fixed" if t["typ"] == "tagnacht" else t["typ"],
                               "user": True, "versions": [version]}
    if t["typ"] == "tagnacht":
        product["day_window"] = "tagstrom_ht"
    return product


def apply(data: dict, entries: list[dict[str, Any]], tariffs: list[dict[str, Any]] = ()) -> dict:
    """Eigene Tarife und Preisänderungen (nach Stichtag sortiert) in die Tarifdaten einarbeiten."""
    out = copy.deepcopy(data)
    for t in tariffs:
        if t.get("art") in SECTION:
            out.setdefault(SECTION[t["art"]], {})[t["id"]] = tariff_product(t)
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
