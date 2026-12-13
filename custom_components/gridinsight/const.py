"""Konstanten für GridInsight."""

from __future__ import annotations

DOMAIN = "gridinsight"
CUSTOM_TARIFF_FILE = "gridinsight_tarife.yaml"

CONF_IMPORT_SENSOR = "import_sensor"
CONF_EXPORT_SENSOR = "export_sensor"
CONF_POWER_SENSOR = "power_sensor"
CONF_POWER_INVERT = "power_invert"
CONF_GRID = "grid"
CONF_METER = "meter"
CONF_GRID_TARIFF = "grid_tariff"
CONF_SMART_METER = "smart_meter_15min"
CONF_FEED_IN_METER = "feed_in_meter"
CONF_SPOT_ENTITY = "spot_entity"
CONF_SUPPLY_CONTRACTS = "supply_contracts"
CONF_FEED_IN_CONTRACTS = "feed_in_contracts"

DEFAULT_GRID = "vorarlberg_ne7"

SERVICE_CALCULATE = "rechnung_berechnen"
SERVICE_BACKFILL = "statistik_nachladen"

PANEL_URL = "gridinsight"
PANEL_ELEMENT = "gridinsight-panel"
STATIC_URL = "/gridinsight_static"
