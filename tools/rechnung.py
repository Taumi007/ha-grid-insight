#!/usr/bin/env python3
"""Stromrechnung nachrechnen (ohne Home Assistant).

Beispiele
---------
Nur Summen von der Rechnung (Normal- und Sommer-Niedertarif-kWh):

    python3 tools/rechnung.py --von 2026-04-01 --bis 2026-09-30 \
        --vertrag 2026-04-01:strom_duo:oeko \
        --kwh 1850 --kwh-sommer 420

Viertelstunden-/Stundenwerte als CSV (Spalten: zeit;kwh[;einspeisung_kwh]):

    python3 tools/rechnung.py --von 2026-11-01 --bis 2026-11-30 \
        --vertrag 2026-04-01:strom_dynamisch --csv verbrauch.csv --spot-csv epex.csv

Bei Summen wird die Menge gleichmäßig auf die Tage verteilt (relevant, wenn sich
Preise innerhalb des Zeitraums ändern).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "gridinsight"))

from tariff import TZ, Contract, CustomerSettings, TariffDB, calculate_period  # noqa: E402


def parse_contract(text: str) -> Contract:
    parts = text.split(":")
    if len(parts) < 2:
        raise argparse.ArgumentTypeError("Format: JJJJ-MM-TT:produkt[:oeko]")
    return Contract(date.fromisoformat(parts[0]), parts[1], len(parts) > 2 and parts[2].lower() in ("oeko", "öko", "oeko+", "1"))


def parse_time(value: str) -> datetime:
    value = value.strip().replace(" ", "T")
    for fmt in ("%d.%m.%YT%H:%M", "%d.%m.%YT%H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=TZ)
        except ValueError:
            pass
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=TZ)


def parse_number(value: str) -> float:
    value = value.strip()
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    return float(value) if value else 0.0


def read_csv(path: str) -> tuple[list, list]:
    imports, exports = [], []
    with open(path, encoding="utf-8-sig") as fh:
        sample = fh.read(2048)
        fh.seek(0)
        dialect = csv.Sniffer().sniff(sample, delimiters=";,\t")
        for row in csv.reader(fh, dialect):
            if not row or not row[0].strip():
                continue
            try:
                when = parse_time(row[0])
            except ValueError:
                continue  # Kopfzeile
            imports.append((when, parse_number(row[1])))
            if len(row) > 2 and row[2].strip():
                exports.append((when, parse_number(row[2])))
    return imports, exports


class CsvSpot:
    """Spotpreise aus CSV: zeit;preis (€/MWh)."""

    def __init__(self, path: str | None) -> None:
        self.prices: dict[datetime, float] = {}
        if path:
            for when, value in read_csv(path)[0]:
                self.prices[when] = value / 10

    def spot(self, when: datetime):
        when = when.astimezone(TZ)
        for minutes in (0, 15, 30, 45):
            key = when.replace(minute=minutes, second=0, microsecond=0)
            if key <= when < key + timedelta(minutes=15) and key in self.prices:
                return self.prices[key]
        hour = when.replace(minute=0, second=0, microsecond=0)
        quarter = [self.prices.get(hour + timedelta(minutes=m)) for m in (0, 15, 30, 45)]
        quarter = [q for q in quarter if q is not None]
        return sum(quarter) / len(quarter) if quarter else None

    def index(self, kind, product, month):
        return None


def spread(von: date, bis: date, kwh_normal: float, kwh_summer: float, db: TariffDB, kwh_night: float = 0.0) -> list:
    """Mengen gleichmäßig auf die Tage verteilen: Normal-/Tagstrom um 8 Uhr,
    Nachtstrom um 2 Uhr, Sommerfenster um 12 Uhr."""
    days = [von + timedelta(days=i) for i in range((bis - von).days + 1)]
    window = db.data["windows"]["summer_midday"]
    summer_days = [d for d in days if d.month in window["months"]]
    out = [(datetime.combine(d, time(8, 0), TZ), kwh_normal / len(days)) for d in days]
    if kwh_night:
        out += [(datetime.combine(d, time(2, 0), TZ), kwh_night / len(days)) for d in days]
    if kwh_summer:
        if not summer_days:
            raise SystemExit("--kwh-sommer angegeben, aber kein Tag im Zeitraum liegt zwischen April und September")
        out += [(datetime.combine(d, time(12, 0), TZ), kwh_summer / len(summer_days)) for d in summer_days]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--von", required=True, type=date.fromisoformat)
    ap.add_argument("--bis", required=True, type=date.fromisoformat, help="letzter Tag (inklusive)")
    ap.add_argument("--vertrag", action="append", type=parse_contract, required=True,
                    help="Liefervertrag JJJJ-MM-TT:produkt[:oeko], mehrfach für Tarifwechsel")
    ap.add_argument("--einspeise-vertrag", action="append", type=parse_contract, default=[])
    ap.add_argument("--kwh", type=float, help="Bezug kWh im Normaltarif bzw. Tagstrom (bzw. gesamt)")
    ap.add_argument("--kwh-nacht", type=float, default=0.0, help="Bezug kWh Nachtstrom (TagNacht/Doppeltarif)")
    ap.add_argument("--kwh-sommer", type=float, default=0.0, help="Bezug kWh im Sommerfenster 1.4.–30.9. 10–16 Uhr")
    ap.add_argument("--einspeisung", type=float, default=0.0, help="Einspeisung kWh gesamt")
    ap.add_argument("--einspeisung-bisher", type=float, default=0.0,
                    help="im Kalenderjahr vor --von bereits eingespeiste kWh (Staffeltarife)")
    ap.add_argument("--csv", help="CSV mit zeit;bezug_kwh[;einspeisung_kwh]")
    ap.add_argument("--spot-csv", help="CSV mit zeit;EPEX-Preis €/MWh (für Dynamisch)")
    ap.add_argument("--tarife", help="zusätzliche Tarif-YAML (z.B. gridinsight_tarife.yaml)")
    ap.add_argument("--zaehler", default="drehstrom", choices=["drehstrom", "wechselstrom"])
    ap.add_argument("--netztarif", default="et", choices=["et", "dt"])
    ap.add_argument("--kein-smartmeter", action="store_true", help="keine 1/4-h-Werte (kein Sommer-/SNAP-Tarif)")
    ap.add_argument("--tage-basis", type=int, default=365)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    db = TariffDB.load(*([args.tarife] if args.tarife else []))
    settings = CustomerSettings(
        meter=args.zaehler,
        grid_tariff=args.netztarif,
        smart_meter_15min=not args.kein_smartmeter,
        days_basis=args.tage_basis,
    )
    start = datetime.combine(args.von, time.min, TZ)
    end = datetime.combine(args.bis + timedelta(days=1), time.min, TZ)

    if args.csv:
        imports, exports = read_csv(args.csv)
        imports = [(t, k) for t, k in imports if start <= t < end]
        exports = [(t, k) for t, k in exports if start <= t < end]
    else:
        if args.kwh is None:
            ap.error("--kwh oder --csv angeben")
        imports = spread(args.von, args.bis, args.kwh, args.kwh_sommer, db, args.kwh_nacht)
        exports = spread(args.von, args.bis, args.einspeisung, 0, db) if args.einspeisung else []

    invoice = calculate_period(
        db, start, end, imports, args.vertrag, settings, CsvSpot(args.spot_csv), exports, args.einspeise_vertrag,
        args.einspeisung_bisher
    )
    if args.json:
        print(json.dumps(invoice.as_dict(), ensure_ascii=False, indent=2))
        return

    print(f"Zeitraum {args.von:%d.%m.%Y} – {args.bis:%d.%m.%Y}   Bezug {invoice.import_kwh:,.3f} kWh")
    print(f"{'':10}{'Position':62}{'Menge':>14}{'Preis':>12}{'Netto €':>11}")
    group = None
    for line in invoice.lines:
        if line.group != group:
            group = line.group
            print(f"{group}")
        unit = "ct/kWh" if line.unit == "kWh" else "€/Jahr"
        rate = f"{line.rate:.4f}" if line.rate is not None else ""
        print(f"{'':10}{line.label:62}{line.quantity:>10,.3f} {line.unit:<4}{rate:>9} {unit[:6]:<6}{line.net:>9.2f}")
    print(f"{'':10}{'Summe netto':>88}{invoice.net:>11.2f}")
    print(f"{'':10}{'  ' + ' / '.join(f'{g} {v:.2f}' for g, v in invoice.groups.items()):>88}")
    for section, base in invoice.vat_bases.items():
        label = f"USt {invoice.vat_rate:.0%} von {base:.2f} ({section})"
        print(f"{'':10}{label:>88}{base * invoice.vat_rate:>11.2f}")
    print(f"{'':10}{'Summe brutto':>88}{invoice.gross:>11.2f}")
    if invoice.feed_in_lines:
        print("Einspeisung")
        for line in invoice.feed_in_lines:
            print(f"{'':10}{line.label:62}{line.quantity:>10,.3f} kWh {line.rate:>9.4f} ct    {line.net:>9.2f}")
        print(f"{'':10}{'Vergütung netto':>88}{invoice.feed_in_net:>11.2f}")
    for warning in invoice.warnings:
        print("Hinweis:", warning)


if __name__ == "__main__":
    main()
