"""Marktdaten: EPEX-Spot-Viertelstundenpreise und Monatsindizes von vkw.at.

Die Parser sind reine Funktionen (ohne HA), damit sie testbar sind.
"""

from __future__ import annotations

import bisect
import html as html_lib
import re
from datetime import datetime, timedelta, timezone
from typing import Any

# Day-Ahead AT, 15-min Auflösung, kostenlos, ohne API-Key (Fraunhofer ISE)
ENERGY_CHARTS_URL = "https://api.energy-charts.info/price"
VKW_FLEX_URL = "https://www.vkw.at/strom-flex"
VKW_PV_FLEX_URL = "https://www.vkw.at/pv-einspeisetarif-flex"

_MONTHS = {
    "jan": 1, "jän": 1, "feb": 2, "mär": 3, "mar": 3, "märz": 3, "apr": 4, "mai": 5,
    "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9, "okt": 10, "nov": 11, "dez": 12,
}


def html_to_lines(page: str) -> list[str]:
    page = re.sub(r"(?s)<script.*?</script>|<style.*?</style>", "", page)
    text = html_lib.unescape(re.sub(r"<[^>]+>", "\n", page))
    return [line.strip() for line in text.split("\n") if line.strip()]


def _num(value: str) -> float:
    return float(value.replace(".", "").replace(",", ".") if "," in value else value)


def _month_no(token: str) -> int | None:
    return _MONTHS.get(token.strip().lower().rstrip("."))


def parse_flex_index(page: str) -> dict[str, float]:
    """Liest den 'Preisverlauf' von vkw.at/strom-flex.

    Rückgabe: {"YYYY-MM": Börsenpreis Phelix-AT Base Month in ct/kWh}
    """
    lines = html_to_lines(page)
    try:
        start = lines.index("Preisverlauf")
    except ValueError:
        return {}
    year = None
    months: list[int] = []
    i = start + 1
    while i < len(lines) and not lines[i].startswith("Börsenpreis"):
        token = lines[i]
        if re.fullmatch(r"\d{4}", token):
            year = int(token)
        elif (m := _month_no(token)) is not None:
            months.append(m)
        i += 1
    if year is None or not months or i >= len(lines):
        return {}
    values: list[float] = []
    i += 1
    while i < len(lines) and len(values) < len(months):
        if re.fullmatch(r"-?\d+(,\d+)?", lines[i]):
            values.append(_num(lines[i]))
        else:
            break
        i += 1
    result: dict[str, float] = {}
    prev = None
    for m, v in zip(months, values):
        if prev is not None and m < prev:
            year += 1
        prev = m
        result[f"{year:04d}-{m:02d}"] = v
    return result


def parse_pv_flex_tariffs(page: str) -> dict[str, float]:
    """Liest die Beispielrechnung von vkw.at/pv-einspeisetarif-flex.

    Rückgabe: {"YYYY-MM": veröffentlichter PV-Einspeisetarif Flex in ct/kWh netto}
    """
    lines = html_to_lines(page)
    months: list[str] = []
    result: dict[str, float] = {}
    i = 0
    while i < len(lines):
        m = re.fullmatch(r"([A-Za-zäÄ]{3,4})\.? (\d{4})", lines[i])
        if m and _month_no(m.group(1)):
            months.append(f"{int(m.group(2)):04d}-{_month_no(m.group(1)):02d}")
        elif lines[i] == "PV-Einspeisetarif Flex" and months:
            values = []
            j = i + 1
            while j < len(lines) and len(values) < len(months):
                vm = re.fullmatch(r"(-?\d+(?:,\d+)?) ct/kWh", lines[j])
                if not vm:
                    break
                values.append(_num(vm.group(1)))
                j += 1
            if len(values) == len(months):
                result.update(dict(zip(months, values)))
                break
            months = []
        i += 1
    return result


def parse_energy_charts(payload: dict[str, Any]) -> dict[datetime, float]:
    """energy-charts.info /price -> {Intervallbeginn (UTC): ct/kWh netto}."""
    out: dict[datetime, float] = {}
    for ts, price in zip(payload.get("unix_seconds", []), payload.get("price", [])):
        if price is None:
            continue
        out[datetime.fromtimestamp(int(ts), tz=timezone.utc)] = float(price) / 10.0
    return out


class MarketCache:
    """Hält Spotpreise und Monatsindizes; implementiert tariff.MarketData."""

    def __init__(self, max_age_days: int | None = 40) -> None:
        self.max_age_days = max_age_days
        self._spot: dict[datetime, float] = {}
        self._keys: list[datetime] = []
        self._interval = timedelta(minutes=15)
        self.indices: dict[str, dict[str, dict[str, float]]] = {"supply": {}, "feed_in": {}}
        self.spot_override: float | None = None  # z.B. aus einer externen Entität

    # -- Spot ---------------------------------------------------------------
    def add_spot(self, prices: dict[datetime, float]) -> None:
        if not prices:
            return
        self._spot.update(prices)
        self._keys = sorted(self._spot)
        if len(self._keys) > 1:
            diffs = [b - a for a, b in zip(self._keys, self._keys[1:])]
            self._interval = min(d for d in diffs if d.total_seconds() > 0)
        if self.max_age_days is None:
            return
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.max_age_days)
        if self._keys and self._keys[0] < cutoff:
            self._spot = {k: v for k, v in self._spot.items() if k >= cutoff}
            self._keys = sorted(self._spot)

    def spot(self, when: datetime) -> float | None:
        when = when.astimezone(timezone.utc)
        idx = bisect.bisect_right(self._keys, when) - 1
        if idx >= 0:
            start = self._keys[idx]
            if when < start + self._interval:
                return self._spot[start]
        return self.spot_override

    def spot_range(self, start: datetime, end: datetime) -> list[tuple[datetime, float]]:
        start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
        return [(k, self._spot[k]) for k in self._keys if start <= k < end]

    @property
    def spot_last(self) -> datetime | None:
        return self._keys[-1] if self._keys else None

    # -- Monatsindizes -------------------------------------------------------
    def set_index(self, kind: str, product: str, values: dict[str, float]) -> None:
        self.indices.setdefault(kind, {}).setdefault(product, {}).update(values)

    def index(self, kind: str, product: str, month: str) -> float | None:
        return self.indices.get(kind, {}).get(product, {}).get(month)

    # -- Persistenz ----------------------------------------------------------
    def as_dict(self) -> dict:
        return {
            "spot": {k.isoformat(): v for k, v in self._spot.items()},
            "indices": self.indices,
        }

    def load_dict(self, data: dict | None) -> None:
        if not data:
            return
        self.add_spot({datetime.fromisoformat(k): float(v) for k, v in data.get("spot", {}).items()})
        for kind, products in (data.get("indices") or {}).items():
            for product, values in products.items():
                self.set_index(kind, product, values)
