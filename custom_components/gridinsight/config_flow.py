"""Config- und Options-Flow für GridInsight."""

from __future__ import annotations

from datetime import date
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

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
    CUSTOM_TARIFF_FILE,
    DEFAULT_GRID,
    DOMAIN,
)
from .tariff import TariffDB

NONE = "none"


def _select(options: list[tuple[str, str]]) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[selector.SelectOptionDict(value=v, label=l) for v, l in options],
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _energy_sensor() -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor", device_class="energy"))


def _sensor_schema(defaults: dict[str, Any]) -> dict:
    def opt(key):
        return {"suggested_value": defaults.get(key)} if defaults.get(key) else {}

    return {
        vol.Required(CONF_IMPORT_SENSOR, default=defaults.get(CONF_IMPORT_SENSOR, vol.UNDEFINED)): _energy_sensor(),
        vol.Optional(CONF_EXPORT_SENSOR, description=opt(CONF_EXPORT_SENSOR)): _energy_sensor(),
        vol.Optional(CONF_POWER_SENSOR, description=opt(CONF_POWER_SENSOR)): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", device_class="power")
        ),
        vol.Optional(CONF_POWER_INVERT, default=defaults.get(CONF_POWER_INVERT, False)): selector.BooleanSelector(),
    }


def _grid_schema(db: TariffDB, defaults: dict[str, Any]) -> dict:
    grids = [(k, v.get("name", k)) for k, v in db.data["grids"].items()]
    return {
        vol.Required(CONF_GRID, default=defaults.get(CONF_GRID, DEFAULT_GRID)): _select(grids),
        vol.Required(CONF_METER, default=defaults.get(CONF_METER, "drehstrom")): _select(
            [("drehstrom", "Drehstrom"), ("wechselstrom", "Wechselstrom")]
        ),
        vol.Required(CONF_GRID_TARIFF, default=defaults.get(CONF_GRID_TARIFF, "et")): _select(
            [("et", "Eintarif"), ("dt", "Doppeltarif (bis 31.3.2026)")]
        ),
        vol.Required(CONF_SMART_METER, default=defaults.get(CONF_SMART_METER, True)): selector.BooleanSelector(),
        vol.Required(CONF_FEED_IN_METER, default=defaults.get(CONF_FEED_IN_METER, NONE)): _select(
            [(NONE, "Kein eigener Einspeisezähler"), ("wechselstrom", "Wechselstrom (≤ 5 kWp)"), ("drehstrom", "Drehstrom")]
        ),
        vol.Optional(
            CONF_SPOT_ENTITY,
            description={"suggested_value": defaults.get(CONF_SPOT_ENTITY)} if defaults.get(CONF_SPOT_ENTITY) else {},
        ): selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor")),
    }


def _supply_schema(db: TariffDB) -> vol.Schema:
    products = [(k, v.get("name", k)) for k, v in db.supply_products().items()]
    return vol.Schema(
        {
            vol.Required("product", default=products[0][0]): _select(products),
            vol.Required("oeko_plus", default=False): selector.BooleanSelector(),
            vol.Required("from", default=date.today().isoformat()): selector.DateSelector(),
        }
    )


def _feed_in_schema(db: TariffDB, allow_none: bool) -> vol.Schema:
    products = [(k, v.get("name", k)) for k, v in db.feed_in_products().items()]
    if allow_none:
        products = [(NONE, "Keine Einspeisung abrechnen"), *products]
    return vol.Schema(
        {
            vol.Required("product", default=products[0][0]): _select(products),
            vol.Required("from", default=date.today().isoformat()): selector.DateSelector(),
        }
    )


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if v not in (None, "")}


class GridInsightConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._db: TariffDB | None = None

    async def _get_db(self) -> TariffDB:
        if self._db is None:
            self._db = await self.hass.async_add_executor_job(TariffDB.load, self.hass.config.path(CUSTOM_TARIFF_FILE))
        return self._db

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._data.update(_clean(user_input))
            return await self.async_step_grid()
        schema = vol.Schema({vol.Required("name", default="Strom"): str, **_sensor_schema({})})
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_grid(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        db = await self._get_db()
        if user_input is not None:
            self._data.update(_clean(user_input))
            return await self.async_step_supply()
        return self.async_show_form(step_id="grid", data_schema=vol.Schema(_grid_schema(db, {})))

    async def async_step_supply(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        db = await self._get_db()
        if user_input is not None:
            self._data[CONF_SUPPLY_CONTRACTS] = [
                {"from": user_input["from"], "product": user_input["product"], "oeko_plus": user_input["oeko_plus"]}
            ]
            if self._data.get(CONF_EXPORT_SENSOR):
                return await self.async_step_feed_in()
            return self._finish()
        return self.async_show_form(step_id="supply", data_schema=_supply_schema(db))

    async def async_step_feed_in(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        db = await self._get_db()
        if user_input is not None:
            if user_input["product"] != NONE:
                self._data[CONF_FEED_IN_CONTRACTS] = [
                    {"from": user_input["from"], "product": user_input["product"], "oeko_plus": False}
                ]
            return self._finish()
        return self.async_show_form(step_id="feed_in", data_schema=_feed_in_schema(db, allow_none=True))

    def _finish(self) -> ConfigFlowResult:
        name = self._data.pop("name", "Strom")
        self._data.setdefault(CONF_FEED_IN_CONTRACTS, [])
        return self.async_create_entry(title=name, data={}, options=self._data)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return GridInsightOptionsFlow()


class GridInsightOptionsFlow(OptionsFlow):
    """Einstellungen ändern und Tarifwechsel mit Stichtag hinzufügen."""

    def __init__(self) -> None:
        self._db: TariffDB | None = None

    async def _get_db(self) -> TariffDB:
        if self._db is None:
            # geladen: mit den im Panel angelegten eigenen Tarifen
            coordinator = getattr(self.config_entry, "runtime_data", None)
            if coordinator is not None and getattr(coordinator, "tariff_db", None) is not None:
                self._db = coordinator.tariff_db
            else:
                self._db = await self.hass.async_add_executor_job(TariffDB.load, self.hass.config.path(CUSTOM_TARIFF_FILE))
        return self._db

    @property
    def _opts(self) -> dict[str, Any]:
        return dict(self.config_entry.options)

    def _save(self, opts: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(title="", data=opts)

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="init",
            menu_options=["sensors", "grid", "add_supply", "add_feed_in", "remove_contract"],
        )

    async def async_step_sensors(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            opts = self._opts
            for key in (CONF_EXPORT_SENSOR, CONF_POWER_SENSOR):
                opts.pop(key, None)
            opts.update(_clean(user_input))
            return self._save(opts)
        return self.async_show_form(step_id="sensors", data_schema=vol.Schema(_sensor_schema(self._opts)))

    async def async_step_grid(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        db = await self._get_db()
        if user_input is not None:
            opts = self._opts
            opts.pop(CONF_SPOT_ENTITY, None)
            opts.update(_clean(user_input))
            return self._save(opts)
        return self.async_show_form(step_id="grid", data_schema=vol.Schema(_grid_schema(db, self._opts)))

    async def async_step_add_supply(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        db = await self._get_db()
        if user_input is not None:
            opts = self._opts
            contracts = [c for c in opts.get(CONF_SUPPLY_CONTRACTS, []) if c["from"] != user_input["from"]]
            contracts.append(
                {"from": user_input["from"], "product": user_input["product"], "oeko_plus": user_input["oeko_plus"]}
            )
            opts[CONF_SUPPLY_CONTRACTS] = sorted(contracts, key=lambda c: c["from"])
            return self._save(opts)
        return self.async_show_form(step_id="add_supply", data_schema=_supply_schema(db))

    async def async_step_add_feed_in(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        db = await self._get_db()
        if user_input is not None:
            opts = self._opts
            contracts = [c for c in opts.get(CONF_FEED_IN_CONTRACTS, []) if c["from"] != user_input["from"]]
            if user_input["product"] != NONE:
                contracts.append({"from": user_input["from"], "product": user_input["product"], "oeko_plus": False})
            opts[CONF_FEED_IN_CONTRACTS] = sorted(contracts, key=lambda c: c["from"])
            return self._save(opts)
        return self.async_show_form(step_id="add_feed_in", data_schema=_feed_in_schema(db, allow_none=False))

    async def async_step_remove_contract(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        db = await self._get_db()
        opts = self._opts
        choices: list[tuple[str, str]] = []
        for kind, key, products in (
            ("supply", CONF_SUPPLY_CONTRACTS, db.supply_products()),
            ("feed_in", CONF_FEED_IN_CONTRACTS, db.feed_in_products()),
        ):
            for i, c in enumerate(opts.get(key, [])):
                label = products.get(c["product"], {}).get("name", c["product"])
                prefix = "Bezug" if kind == "supply" else "Einspeisung"
                oeko = " + Öko+" if c.get("oeko_plus") else ""
                choices.append((f"{kind}:{i}", f"{prefix} ab {c['from']}: {label}{oeko}"))
        if user_input is not None:
            remove = set(user_input.get("contracts", []))
            for kind, key in (("supply", CONF_SUPPLY_CONTRACTS), ("feed_in", CONF_FEED_IN_CONTRACTS)):
                opts[key] = [c for i, c in enumerate(opts.get(key, [])) if f"{kind}:{i}" not in remove]
            if not opts.get(CONF_SUPPLY_CONTRACTS):
                return self.async_show_form(
                    step_id="remove_contract",
                    data_schema=self._remove_schema(choices),
                    errors={"base": "need_supply"},
                )
            return self._save(opts)
        return self.async_show_form(step_id="remove_contract", data_schema=self._remove_schema(choices))

    @staticmethod
    def _remove_schema(choices: list[tuple[str, str]]) -> vol.Schema:
        return vol.Schema(
            {
                vol.Optional("contracts", default=[]): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[selector.SelectOptionDict(value=v, label=l) for v, l in choices],
                        multiple=True,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                )
            }
        )
