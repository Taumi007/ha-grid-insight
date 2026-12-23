"""Sensoren von GridInsight."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import GridInsightCoordinator

EUR = "EUR"
EUR_KWH = "EUR/kWh"
EUR_H = "EUR/h"
EUR_A = "EUR/a"

_PERIOD_LABEL = {"day": "heute", "month": "monat", "year": "jahr"}


def _r(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


def _ct(values: dict[str, float], vat: float, gross: bool = True) -> dict[str, float]:
    factor = (1 + vat) if gross else 1
    return {k: round(v * factor, 4) for k, v in values.items()}


@dataclass(frozen=True, kw_only=True)
class GridInsightSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any]], Any]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    last_reset_fn: Callable[[dict[str, Any]], datetime] | None = None
    feed_in: bool = False


# --- Bezug ----------------------------------------------------------------

def _energy_price(d):
    p = d["supply"]
    return None if p is None else p.gross(p.energy_total) / 100


def _energy_attrs(d):
    p = d["supply"]
    if p is None:
        return {"fehler": d.get("supply_error")}
    return {
        "produkt": p.product_name,
        "oeko_plus": p.oeko_plus,
        "tarifzone": p.energy_band,
        "netto_ct_kwh": _r(p.energy_total),
        "brutto_ct_kwh": _r(p.gross(p.energy_total)),
        "energiepreis_ct_kwh_brutto": _r(p.gross(p.energy)),
        "oeko_plus_ct_kwh_brutto": _r(p.gross(p.oeko)),
        "boersenpreis_ct_kwh_netto": _r(p.spot),
        "ust_satz": p.vat_rate,
    }


def _total_price(d):
    p = d["supply"]
    return None if p is None else p.gross(p.total) / 100


def _total_attrs(d):
    p = d["supply"]
    if p is None:
        return {"fehler": d.get("supply_error")}
    return {
        "produkt": p.product_name,
        "tarifzone_energie": p.energy_band,
        "tarifzone_netz": p.grid_band,
        "netto_ct_kwh": _r(p.total),
        "brutto_ct_kwh": _r(p.gross(p.total)),
        "nebenkosten_ct_kwh_brutto": _r(p.gross(p.side_costs)),
        "bestandteile_ct_kwh_brutto": _ct(p.components(), p.vat_rate),
    }


def _period_value(period):
    return lambda d: round(d["periods"][period]["total_gross"], 2)


def _period_attrs(period):
    def fn(d):
        info = d["periods"][period]
        vat = d["fixed"].vat_rate
        return {
            "bezug_kwh": round(info["kwh"], 3),
            "verbrauchsabhaengig_eur": round(info["variable_gross"], 2),
            "fixkosten_anteilig_eur": round(info["fixed_gross"], 2),
            "verbrauchsabhaengig_netto_eur": {k: round(v, 2) for k, v in info["variable_net"].items()},
            "fixkosten_anteilig_netto_eur": {k: round(v, 2) for k, v in info["fixed_net"].items() if v},
            "durchschnitt_ct_kwh_brutto": round(info["total_gross"] / info["kwh"] * 100, 2) if info["kwh"] >= 1 else None,
            "ust_satz": vat,
        }
    return fn


def _fixed_value(d):
    return round(d["fixed"].total_gross, 2)


def _fixed_attrs(d):
    fc = d["fixed"]
    return {
        "netto_eur": round(fc.total, 2),
        "bestandteile_brutto_eur": {k: round(v * (1 + fc.vat_rate), 2) for k, v in fc.components().items() if v},
        "pro_monat_eur": round(fc.total_gross / 12, 2),
        "pro_tag_eur": round(fc.total_gross / 365, 4),
    }


def _cost_per_hour(d):
    p, kw = d["supply"], d.get("power_kw")
    if p is None or kw is None:
        return None
    return round(max(kw, 0.0) * p.gross(p.total) / 100, 4)


def _cost_per_hour_attrs(d):
    p, kw = d["supply"], d.get("power_kw")
    attrs: dict[str, Any] = {"leistung_kw": _r(kw, 3)}
    if p is not None and kw is not None:
        fixed_per_h = d["fixed"].total_gross / 365 / 24
        attrs["fixkosten_pro_stunde_eur"] = round(fixed_per_h, 4)
        attrs["inkl_fixkosten_eur_h"] = round(max(kw, 0.0) * p.gross(p.total) / 100 + fixed_per_h, 4)
        attrs["nur_energie_eur_h"] = round(max(kw, 0.0) * p.gross(p.energy_total) / 100, 4)
    return attrs


def _total_cost(d):
    return round(d["import_total"]["gross"], 4)


def _total_cost_attrs(d):
    return {"bezug_kwh": round(d["import_total"]["kwh"], 3)}


# --- Einspeisung ------------------------------------------------------------

def _feed_price(d):
    fp = d.get("feed_in")
    if fp is None:
        return None
    return fp.price / 100 if fp.condition_ok else None


def _feed_attrs(d):
    fp = d.get("feed_in")
    if fp is None:
        return {"fehler": d.get("feed_in_error")}
    return {
        "produkt": fp.product_name,
        "ct_kwh": _r(fp.price),
        "geschaetzt": fp.estimated,
        "index_monat": fp.index_month,
        "staffel": fp.tier_label,
        "bedingung_erfuellt": fp.condition_ok,
        "hinweis": fp.note,
    }


def _feed_period(period):
    return lambda d: round(d["feed_in_periods"][period]["revenue"], 2)


def _feed_period_attrs(period):
    def fn(d):
        info = d["feed_in_periods"][period]
        return {
            "einspeisung_kwh": round(info["kwh"], 3),
            "durchschnitt_ct_kwh": round(info["revenue"] / info["kwh"] * 100, 2) if info["kwh"] >= 1 else None,
        }
    return fn


def _feed_per_hour(d):
    fp, kw = d.get("feed_in"), d.get("power_kw")
    if fp is None or kw is None:
        return None
    return round(max(-kw, 0.0) * fp.price / 100, 4)


def _feed_total(d):
    return round(d["export_total"]["gross"], 4)


def _forecast_value(d):
    fc = d.get("feed_in_forecast")
    if fc is None or fc["methode"] == "zu_wenig_daten":
        return None
    return round(d["feed_in_periods"]["year"]["revenue"] + fc["rest_eur"], 2)


def _forecast_attrs(d):
    fc = d.get("feed_in_forecast")
    if fc is None:
        return None
    year = d["feed_in_periods"]["year"]
    kwh = year["kwh"] + fc["rest_kwh"]
    total = year["revenue"] + fc["rest_eur"]
    return {
        "bisher_eur": round(year["revenue"], 2),
        "bisher_kwh": round(year["kwh"], 1),
        "erwartet_rest_eur": round(fc["rest_eur"], 2),
        "erwartet_rest_kwh": round(fc["rest_kwh"], 1),
        "einspeisung_jahr_kwh": round(kwh, 1),
        "durchschnitt_ct_kwh": round(total / kwh * 100, 2) if kwh >= 1 else None,
        "methode": fc["methode"],
        "basis": fc["basis"],
        "preis_geschaetzt": fc["geschaetzt"],
        "rest_kwh_je_monat": fc["monate"],
    }


# --- Bilanz (Kosten minus Einspeiseerlös) ------------------------------------

def _balance_value(period):
    return lambda d: round(d["periods"][period]["total_gross"] - d["feed_in_periods"][period]["revenue"], 2)


def _balance_attrs(period):
    def fn(d):
        cost, feed = d["periods"][period], d["feed_in_periods"][period]
        return {
            "kosten_eur": round(cost["total_gross"], 2),
            "einspeiseerloes_eur": round(feed["revenue"], 2),
            "bezug_kwh": round(cost["kwh"], 3),
            "einspeisung_kwh": round(feed["kwh"], 3),
            "netto_bezug_kwh": round(cost["kwh"] - feed["kwh"], 3),
        }
    return fn


DESCRIPTIONS: tuple[GridInsightSensorDescription, ...] = (
    GridInsightSensorDescription(
        key="energiepreis",
        translation_key="energiepreis",
        native_unit_of_measurement=EUR_KWH,
        suggested_display_precision=4,
        value_fn=_energy_price,
        attrs_fn=_energy_attrs,
    ),
    GridInsightSensorDescription(
        key="strompreis_gesamt",
        translation_key="strompreis_gesamt",
        native_unit_of_measurement=EUR_KWH,
        suggested_display_precision=4,
        value_fn=_total_price,
        attrs_fn=_total_attrs,
    ),
    *(
        GridInsightSensorDescription(
            key=f"kosten_{_PERIOD_LABEL[p]}",
            translation_key=f"kosten_{_PERIOD_LABEL[p]}",
            native_unit_of_measurement=EUR,
            device_class=SensorDeviceClass.MONETARY,
            state_class=SensorStateClass.TOTAL,
            suggested_display_precision=2,
            value_fn=_period_value(p),
            attrs_fn=_period_attrs(p),
            last_reset_fn=(lambda pp: lambda d: d["periods"][pp]["start"])(p),
        )
        for p in ("day", "month", "year")
    ),
    GridInsightSensorDescription(
        key="fixkosten_jahr",
        translation_key="fixkosten_jahr",
        native_unit_of_measurement=EUR_A,
        suggested_display_precision=2,
        value_fn=_fixed_value,
        attrs_fn=_fixed_attrs,
    ),
    GridInsightSensorDescription(
        key="kosten_pro_stunde",
        translation_key="kosten_pro_stunde",
        native_unit_of_measurement=EUR_H,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=3,
        value_fn=_cost_per_hour,
        attrs_fn=_cost_per_hour_attrs,
    ),
    GridInsightSensorDescription(
        key="kosten_gesamt",
        translation_key="kosten_gesamt",
        native_unit_of_measurement=EUR,
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_fn=_total_cost,
        attrs_fn=_total_cost_attrs,
    ),
    # Einspeisung
    GridInsightSensorDescription(
        key="einspeiseverguetung",
        translation_key="einspeiseverguetung",
        native_unit_of_measurement=EUR_KWH,
        suggested_display_precision=4,
        value_fn=_feed_price,
        attrs_fn=_feed_attrs,
        feed_in=True,
    ),
    *(
        GridInsightSensorDescription(
            key=f"erloes_{_PERIOD_LABEL[p]}",
            translation_key=f"erloes_{_PERIOD_LABEL[p]}",
            native_unit_of_measurement=EUR,
            device_class=SensorDeviceClass.MONETARY,
            state_class=SensorStateClass.TOTAL,
            suggested_display_precision=2,
            value_fn=_feed_period(p),
            attrs_fn=_feed_period_attrs(p),
            last_reset_fn=(lambda pp: lambda d: d["feed_in_periods"][pp]["start"])(p),
            feed_in=True,
        )
        for p in ("day", "month", "year")
    ),
    GridInsightSensorDescription(
        key="erloes_pro_stunde",
        translation_key="erloes_pro_stunde",
        native_unit_of_measurement=EUR_H,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=3,
        value_fn=_feed_per_hour,
        feed_in=True,
    ),
    GridInsightSensorDescription(
        key="erloes_gesamt",
        translation_key="erloes_gesamt",
        native_unit_of_measurement=EUR,
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        value_fn=_feed_total,
        feed_in=True,
    ),
    GridInsightSensorDescription(
        key="erloes_prognose_jahr",
        translation_key="erloes_prognose_jahr",
        native_unit_of_measurement=EUR,
        device_class=SensorDeviceClass.MONETARY,
        suggested_display_precision=2,
        value_fn=_forecast_value,
        attrs_fn=_forecast_attrs,
        feed_in=True,
    ),
    # Bilanz: Stromkosten minus Einspeiseerlös
    *(
        GridInsightSensorDescription(
            key=f"bilanz_{_PERIOD_LABEL[p]}",
            translation_key=f"bilanz_{_PERIOD_LABEL[p]}",
            native_unit_of_measurement=EUR,
            device_class=SensorDeviceClass.MONETARY,
            state_class=SensorStateClass.TOTAL,
            suggested_display_precision=2,
            value_fn=_balance_value(p),
            attrs_fn=_balance_attrs(p),
            last_reset_fn=(lambda pp: lambda d: d["periods"][pp]["start"])(p),
            feed_in=True,
        )
        for p in ("day", "month", "year")
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator: GridInsightCoordinator = entry.runtime_data
    async_add_entities(
        GridInsightSensor(coordinator, entry, desc)
        for desc in DESCRIPTIONS
        if not desc.feed_in or coordinator.has_feed_in
    )


class GridInsightSensor(CoordinatorEntity[GridInsightCoordinator], SensorEntity):
    _attr_has_entity_name = True
    entity_description: GridInsightSensorDescription

    def __init__(self, coordinator: GridInsightCoordinator, entry: ConfigEntry, desc: GridInsightSensorDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = desc
        self._attr_unique_id = f"{entry.entry_id}_{desc.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="GridInsight",
            model="Stromkosten & Tarife",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data is not None

    @property
    def native_value(self):
        try:
            return self.entity_description.value_fn(self.coordinator.data)
        except (KeyError, TypeError, ZeroDivisionError):
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attrs_fn
        if fn is None or self.coordinator.data is None:
            return None
        try:
            return fn(self.coordinator.data)
        except (KeyError, TypeError):
            return None

    @property
    def last_reset(self) -> datetime | None:
        fn = self.entity_description.last_reset_fn
        if fn is None or self.coordinator.data is None:
            return None
        return fn(self.coordinator.data)
