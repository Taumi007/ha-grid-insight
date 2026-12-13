"""Eigene Rechnungen erfassen und mit der Berechnung vergleichen.

Reines Python (ohne Home Assistant), damit es sich direkt testen lässt.

Jede Rechnung wird zweimal nachgerechnet:

* **aus dem Zähler**: mit den Stundenwerten aus der Langzeitstatistik;
* **mit Rechnungsmengen**: dieselbe Stundenverteilung, aber auf die kWh der
  Rechnung skaliert (bei Tag/Nacht je Zählwerk).  Gibt es keine Zählerdaten
  (z. B. vor dem HA-Start), werden die Mengen gleichmäßig auf die Stunden
  verteilt.

So sieht man, ob eine Abweichung vom Zähler kommt (gemessene Menge weicht ab)
oder vom Tarif (Rechnung mit gleichen Mengen weicht ab).

Rechnungen über das Messentgelt des Einspeisezählers (Art ``messentgelt``,
z. B. eigene Monatsrechnungen des Lieferanten) haben keine Menge: verglichen
wird mit dem Messpreis aus den Netztarifen für die Tage, an denen ein
Einspeisevertrag läuft.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable

try:
    from .tariff import (TZ, Contract, CustomerSettings, MarketData, TariffDB, active_contract, calculate_period,
                         fixed_costs, to_local)
except ImportError:  # direkt importiert (Tests, Werkzeuge)
    from tariff import (TZ, Contract, CustomerSettings, MarketData, TariffDB, active_contract,  # type: ignore
                        calculate_period, fixed_costs, to_local)

KINDS = ("bezug", "einspeisung", "messentgelt")
KIND_NAMES = {"bezug": "Strombezug", "einspeisung": "Einspeisung", "messentgelt": "Zählergebühr Einspeisung"}
GROUPS = ("energie", "netz", "abgaben", "zuschuss")
GROUP_NAMES = {"energie": "Energie", "netz": "Netz", "abgaben": "Abgaben", "zuschuss": "Zuschuss"}
MAX_DAYS = 400
TEXT_MAX = 80


class InvoiceError(ValueError):
    """Ungültige Eingabe (Meldung ist für Benutzer gedacht)."""


def _num(value: Any, name: str, allow_negative: bool = False) -> float | None:
    if value in (None, ""):
        return None
    try:
        out = float(str(value).replace(",", "."))
    except ValueError as err:
        raise InvoiceError(f"{name}: keine Zahl") from err
    if out != out or abs(out) > 1e7:
        raise InvoiceError(f"{name}: ungültiger Wert")
    if out < 0 and not allow_negative:
        raise InvoiceError(f"{name}: darf nicht negativ sein")
    return out


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())[:TEXT_MAX]


def normalize(data: dict[str, Any]) -> dict[str, Any]:
    """Eingabe prüfen und in die gespeicherte Form bringen."""
    kind = data.get("art", "bezug")
    if kind not in KINDS:
        raise InvoiceError("Art muss Bezug, Einspeisung oder Zählergebühr sein")
    try:
        von = date.fromisoformat(str(data.get("von")))
        bis = date.fromisoformat(str(data.get("bis")))
    except ValueError as err:
        raise InvoiceError("Zeitraum: Datum im Format JJJJ-MM-TT") from err
    if bis < von:
        raise InvoiceError("Zeitraum: Ende liegt vor dem Beginn")
    if (bis - von).days >= MAX_DAYS:
        raise InvoiceError(f"Zeitraum: höchstens {MAX_DAYS} Tage")
    brutto = _num(data.get("brutto"), "Betrag brutto", allow_negative=True)
    if brutto is None:
        raise InvoiceError("Betrag brutto fehlt")
    out: dict[str, Any] = {
        "id": str(data.get("id") or uuid.uuid4().hex),
        "art": kind,
        "von": von.isoformat(),
        "bis": bis.isoformat(),
        "bezeichnung": _text(data.get("bezeichnung")),
        "brutto": round(brutto, 2),
        "kwh": _num(data.get("kwh"), "Menge"),
        "kwh_tag": _num(data.get("kwh_tag"), "Tagstrom"),
        "kwh_nacht": _num(data.get("kwh_nacht"), "Nachtstrom"),
        "netto": _num(data.get("netto"), "Betrag netto", allow_negative=True),
        "gruppen": {},
    }
    for group in GROUPS:
        value = _num((data.get("gruppen") or {}).get(group), GROUP_NAMES[group], allow_negative=True)
        if value is not None:
            out["gruppen"][group] = round(value, 2)
    if kind == "einspeisung":
        out["kwh_tag"] = out["kwh_nacht"] = None
        out["gruppen"] = {}
    elif kind == "messentgelt":
        out.update(kwh=None, kwh_tag=None, kwh_nacht=None, gruppen={})
    if out["kwh_tag"] is not None or out["kwh_nacht"] is not None:
        if out["kwh_tag"] is None or out["kwh_nacht"] is None:
            raise InvoiceError("Tag- und Nachtstrom bitte beide angeben")
        total = out["kwh_tag"] + out["kwh_nacht"]
        if out["kwh"] is None:
            out["kwh"] = total
        elif abs(out["kwh"] - total) > 1.5:
            raise InvoiceError("Menge passt nicht zur Summe aus Tag- und Nachtstrom")
    return out


# ---------------------------------------------------------------------------
# Mengen
# ---------------------------------------------------------------------------

def period_bounds(inv: dict[str, Any]) -> tuple[datetime, datetime]:
    start = datetime.combine(date.fromisoformat(inv["von"]), time.min, TZ)
    end = datetime.combine(date.fromisoformat(inv["bis"]) + timedelta(days=1), time.min, TZ)
    return start, end


def _hours(start: datetime, end: datetime) -> list[datetime]:
    out, t = [], start.astimezone(TZ)
    while t < end:
        out.append(t)
        t = (t + timedelta(hours=1)).astimezone(TZ)
    return out


def day_window(db: TariffDB) -> str | None:
    """Zeitfenster der Tag-/Nacht-Zählwerke (falls hinterlegt)."""
    return "tagstrom_ht" if "tagstrom_ht" in db.data.get("windows", {}) else None


def scaled_rows(
    db: TariffDB,
    rows: list[tuple[datetime, float]],
    start: datetime,
    end: datetime,
    total: float | None,
    tag: float | None = None,
    nacht: float | None = None,
) -> list[tuple[datetime, float]]:
    """Stundenwerte auf die Rechnungsmengen skalieren.

    Ohne passende Messwerte werden die Mengen gleichmäßig auf die Stunden
    (bei Tag/Nacht: auf die Stunden des jeweiligen Zählwerks) verteilt.
    """
    rows = [(t, k) for t, k in rows if start <= t < end]
    window = day_window(db)
    if tag is not None and nacht is not None and window:
        def is_day(t: datetime) -> bool:
            return db.window_active(window, to_local(t))

        out = []
        for want, flag in ((tag, True), (nacht, False)):
            part = [(t, k) for t, k in rows if is_day(t) == flag]
            out += _scale(part, want, [h for h in _hours(start, end) if is_day(h) == flag])
        return sorted(out)
    if total is None:
        return rows
    return _scale(rows, total, _hours(start, end))


def _scale(rows: list[tuple[datetime, float]], want: float, hours: list[datetime]) -> list[tuple[datetime, float]]:
    have = sum(k for _, k in rows)
    if want <= 0:
        return []
    if have > 0:
        factor = want / have
        return [(t, k * factor) for t, k in rows]
    if not hours:
        return []
    return [(h, want / len(hours)) for h in hours]


# ---------------------------------------------------------------------------
# Vergleich
# ---------------------------------------------------------------------------

def _summary(calc) -> dict[str, Any]:
    groups = {g.lower(): v for g, v in calc.groups.items()}
    return {
        "netto": round(calc.net, 2),
        "brutto": round(calc.gross, 2),
        "gruppen": groups,
        "kwh": round(calc.import_kwh, 1),
        "positionen": calc.as_dict()["positionen"],
    }


def compare_invoice(
    db: TariffDB,
    inv: dict[str, Any],
    imports: list[tuple[datetime, float]],
    exports: list[tuple[datetime, float]],
    contracts: Iterable[Contract],
    feed_in_contracts: Iterable[Contract],
    settings: CustomerSettings,
    market: MarketData | None = None,
    export_before: float = 0.0,
) -> dict[str, Any]:
    """Eine Rechnung nachrechnen: aus dem Zähler und mit den Rechnungsmengen."""
    contracts = list(contracts)
    feed_in_contracts = list(feed_in_contracts)
    start, end = period_bounds(inv)
    imports = [(t, k) for t, k in imports if start <= t < end]
    exports = [(t, k) for t, k in exports if start <= t < end]
    warnings: list[str] = []
    calc_warnings: dict[str, list[str]] = {}     # je Rechenweg; gezeigt wird einer
    result: dict[str, Any] = {"id": inv["id"], "zaehler": None, "mengen": None}

    if inv["art"] == "messentgelt":
        # reiner Tarifvergleich ohne Menge -> wie "mit Rechnungsmengen"
        result["mengen"] = meter_fee(db, inv, feed_in_contracts, settings)
        result["gemessen_kwh"] = None
        if not feed_in_contracts:
            warnings.append("Kein Einspeisevertrag hinterlegt")
        elif settings.feed_in_meter == "none":
            warnings.append("In den Einstellungen ist kein eigener Einspeisezähler gewählt – berechnet 0 €")
        result["mengen"]["abweichung"] = round(inv["brutto"] - result["mengen"]["brutto"], 2)
        result["hinweise"] = warnings
        return result

    if inv["art"] == "einspeisung":
        measured = sum(k for _, k in exports)
        result["gemessen_kwh"] = round(measured, 1)

        def credit(rows, way):
            calc = calculate_period(db, start, end, [], contracts, settings, market, rows, feed_in_contracts, export_before)
            calc_warnings[way] = calc.warnings
            return {"brutto": round(calc.feed_in_net, 2), "netto": round(calc.feed_in_net, 2),
                    "kwh": round(calc.export_kwh, 1),
                    "positionen": calc.as_dict()["einspeisung_positionen"]}

        if not feed_in_contracts:
            warnings.append("Kein Einspeisevertrag hinterlegt")
        if measured > 0:
            result["zaehler"] = credit(exports, "zaehler")
        if inv["kwh"]:
            result["mengen"] = credit(scaled_rows(db, exports, start, end, inv["kwh"]), "mengen")
    else:
        measured = sum(k for _, k in imports)
        result["gemessen_kwh"] = round(measured, 1)

        def bill(rows, way):
            calc = calculate_period(db, start, end, rows, contracts, settings, market)
            calc_warnings[way] = calc.warnings
            return _summary(calc)

        if measured > 0:
            result["zaehler"] = bill(imports, "zaehler")
        if inv["kwh"] or inv["kwh_tag"] is not None:
            result["mengen"] = bill(scaled_rows(db, imports, start, end, inv["kwh"], inv["kwh_tag"], inv["kwh_nacht"]), "mengen")

    warnings += calc_warnings.get("mengen", calc_warnings.get("zaehler", []))

    if measured <= 0:
        warnings.append("Keine Zählerdaten für diesen Zeitraum")
    if result["mengen"] is None and inv["kwh"] is None:
        warnings.append("Menge von der Rechnung fehlt – nur Vergleich mit dem Zähler")
    for key in ("zaehler", "mengen"):
        if result[key] is not None:
            result[key]["abweichung"] = round(inv["brutto"] - result[key]["brutto"], 2)
    result["hinweise"] = warnings
    return result


def meter_fee(
    db: TariffDB, inv: dict[str, Any], feed_in_contracts: Iterable[Contract], settings: CustomerSettings
) -> dict[str, Any]:
    """Messentgelt des Einspeisezählers im Rechnungszeitraum (tageweise, wie die Fixkosten)."""
    feed_in_contracts = list(feed_in_contracts)
    day, last = date.fromisoformat(inv["von"]), date.fromisoformat(inv["bis"])
    # (Jahrespreis netto, USt) -> Tage
    groups: dict[tuple[float, float], int] = {}
    while day <= last:
        if active_contract(feed_in_contracts, day) is not None:
            fc = fixed_costs(db, day, [], settings, True)
            if fc.feed_in_metering:
                k = (round(fc.feed_in_metering, 4), fc.vat_rate)
                groups[k] = groups.get(k, 0) + 1
        day += timedelta(days=1)
    lines, net, gross = [], 0.0, 0.0
    for (year, vat), days in sorted(groups.items()):
        amount = year * days / settings.days_basis
        net += amount
        gross += amount * (1 + vat)
        lines.append({"gruppe": "Netz", "position": "Messentgelt Einspeisezähler", "menge": days, "einheit": "Tage",
                      "preis": year, "netto_eur": round(amount, 2)})
    return {"netto": round(net, 2), "brutto": round(gross, 2), "kwh": None, "positionen": lines}
