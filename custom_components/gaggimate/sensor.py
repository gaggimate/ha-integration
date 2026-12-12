"""Sensor platform for GaggiMate integration."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    UnitOfMass,
    UnitOfPressure,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DOMAIN,
    MODE_ICONS,
    MODE_NAMES,
    MachineMode,
    UNIQUE_ID_CURRENT_PRESSURE,
    UNIQUE_ID_CURRENT_TEMP,
    UNIQUE_ID_CURRENT_WEIGHT,
    UNIQUE_ID_HW_MODEL,
    UNIQUE_ID_LATEST_VERSION,
    UNIQUE_ID_MODE,
    UNIQUE_ID_PUMP_FLOW,
    UNIQUE_ID_SCALE_CONNECTED,
    UNIQUE_ID_SELECTED_PROFILE,
    UNIQUE_ID_SHOT_VOLUME_PROGRESS,
    UNIQUE_ID_PROCESS_PHASE,
    UNIQUE_ID_STATUS,
    UNIQUE_ID_SW_CONTROLLER,
    UNIQUE_ID_SW_DISPLAY,
    UNIQUE_ID_TARGET_PRESSURE,
    UNIQUE_ID_TARGET_TEMP,
    UNIQUE_ID_TARGET_VOLUME,
    UNIQUE_ID_UPDATE_CONTROLLER,
    UNIQUE_ID_UPDATE_DISPLAY,
    UNIQUE_ID_WATER_LEVEL,
    UNIQUE_ID_TOF_DISTANCE,
    UNIQUE_ID_WARNING_WATER,
    UNIQUE_ID_WARNING_TEMPERATURE,
    UNIQUE_ID_WARNING_SWITCH,
    UNIQUE_ID_WARNING_FLUSH,
    UNIQUE_ID_WARNING_SCALE_CONNECTED,
    UNIQUE_ID_WARNING_SCALE_BATTERY,
    UNIQUE_ID_WARNING_BACKFLUSH,
    UNIQUE_ID_WARNING_DESCALING,
    UNIQUE_ID_SYSTEM_STATE,
    UNIQUE_ID_LINK_TYPE,
    UNIQUE_ID_LINK_RSSI,
    UNIQUE_ID_LINK_LATENCY,
    UNIQUE_ID_LINK_RETRANSMITS,
    UNIQUE_ID_SCALE_BATTERY,
    UNIQUE_ID_SCALE_SOURCE,
    UNIQUE_ID_HEATER_POWER,
    UNIQUE_ID_PUMP_POWER,
    UNIQUE_ID_PUCK_RESISTANCE,
    UNIQUE_ID_PUCK_FLOW,
    UNIQUE_ID_TARGET_FLOW,
    UNIQUE_ID_WATER_PUMPED,
    UNIQUE_ID_STEAM_TEMPERATURE,
    UNIQUE_ID_TARGET_STEAM_TEMPERATURE,
)
from .coordinator import GaggiMateCoordinator
from .entity import GaggiMateEntity, async_setup_gated, cap, has_key, has_warning_key

_LOGGER = logging.getLogger(__name__)

# GaggiMateEntity is re-exported: other platforms import it from here
__all__ = ["GaggiMateEntity", "GaggiMateSensor", "GaggiMateSensorEntityDescription", "SENSORS"]

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class GaggiMateSensorEntityDescription(SensorEntityDescription):
    """Describe a GaggiMate sensor."""

    value_fn: Callable[[dict[str, Any], GaggiMateCoordinator], Any]
    available_fn: Callable[[dict[str, Any], GaggiMateCoordinator], bool] | None = None
    icon_fn: Callable[[dict[str, Any], GaggiMateCoordinator], str] | None = None
    extra_attrs_fn: Callable[[dict[str, Any], GaggiMateCoordinator], dict[str, Any]] | None = None
    supported_fn: Callable[[dict[str, Any]], bool] | None = None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GaggiMate sensors."""
    coordinator: GaggiMateCoordinator = hass.data[DOMAIN][entry.entry_id]

    async_setup_gated(coordinator, entry, async_add_entities, SENSORS, GaggiMateSensor)


class GaggiMateSensor(GaggiMateEntity, SensorEntity):
    """Generic GaggiMate sensor driven by descriptions."""

    entity_description: GaggiMateSensorEntityDescription

    def __init__(
        self,
        coordinator: GaggiMateCoordinator,
        entry: ConfigEntry,
        description: GaggiMateSensorEntityDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, entry)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.host}_{description.key}"
        self._attr_translation_key = description.key

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        if not super().available:
            return False
        if self.entity_description.available_fn:
            data = self.coordinator.data or {}
            return self.entity_description.available_fn(data, self.coordinator)
        return True

    @property
    def native_value(self):
        """Return the current value."""
        data = self.coordinator.data or {}
        return self.entity_description.value_fn(data, self.coordinator)

    @property
    def icon(self) -> str | None:
        """Return dynamic icon when provided."""
        data = self.coordinator.data or {}
        if self.entity_description.icon_fn:
            return self.entity_description.icon_fn(data, self.coordinator)
        return self.entity_description.icon

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return any extra attributes."""
        data = self.coordinator.data or {}
        if self.entity_description.extra_attrs_fn:
            return self.entity_description.extra_attrs_fn(data, self.coordinator)
        return {}


ICON_WATER = "mdi:water"
ICON_WATER_SYNC = "mdi:water-sync"
ICON_SCALE = "mdi:scale"
ICON_THERMOMETER = "mdi:thermometer"
ICON_COFFEE_MAKER = "mdi:coffee-maker"

STATUS_ICONS = {
    "Idle": "mdi:coffee-maker-outline",
    "Brewing": "mdi:coffee",
    "Steaming": "mdi:cloud",
    "Grinding": "mdi:grain",
    "Pouring Water": ICON_WATER,
}


def _get_status(data: dict[str, Any]) -> str:
    """Derive machine activity status from process and mode data."""
    process = data.get("process") or {}
    process_active = process.get("a") == 1
    grind_active = data.get("gact") == 1
    mode = data.get("m")

    if grind_active or (process_active and process.get("s") == "grind"):
        return "Grinding"
    if process_active and process.get("s") in ("brew", "infusion"):
        return "Brewing"
    if process_active and mode == MachineMode.STEAM:
        return "Steaming"
    if process_active and mode == MachineMode.WATER:
        return "Pouring Water"
    return "Idle"


def _get_status_icon(data: dict[str, Any], _: GaggiMateCoordinator) -> str:
    """Return icon for the current status."""
    return STATUS_ICONS.get(_get_status(data), "mdi:coffee-maker-outline")


def _get_status_attrs(data: dict[str, Any], _: GaggiMateCoordinator) -> dict[str, Any]:
    """Return extra attributes for the status sensor."""
    process = data.get("process") or {}
    attrs: dict[str, Any] = {}
    if process.get("e") is not None:
        attrs["elapsed_seconds"] = round(process["e"] / 1000, 1)
    return attrs


def _get_mode_name(data: dict[str, Any]) -> str | None:
    """Map raw mode to friendly name."""
    mode_value = data.get("m")
    if mode_value is None:
        return None
    try:
        return MODE_NAMES.get(MachineMode(mode_value), "Unknown")
    except ValueError:
        return "Unknown"


def _get_mode_icon(data: dict[str, Any]) -> str:
    """Map raw mode to icon."""
    mode_value = data.get("m")
    if mode_value is None:
        return ICON_COFFEE_MAKER
    try:
        return MODE_ICONS.get(MachineMode(mode_value), ICON_COFFEE_MAKER)
    except ValueError:
        return ICON_COFFEE_MAKER


def _scale_connection(data: dict[str, Any]) -> str | None:
    """Map the raw scale-connected flag to a label."""
    connected = data.get("bc")
    if connected is None:
        return None
    return "Connected" if connected else "Disconnected"


def _shot_volume_progress(data: dict[str, Any]) -> float | None:
    """Return the volumetric shot progress, or None for other process types."""
    process = data.get("process") or {}
    if process.get("tt") != "volumetric":
        return None
    return _quantize(process.get("pp"), 1)


class DeadbandFilter:
    """Suppress value changes smaller than a deadband threshold."""

    def __init__(self, deadband: float) -> None:
        self._deadband = deadband
        self._last_value: float | None = None

    def __call__(self, value: float | None) -> float | None:
        """Return *value* only when it exceeds the deadband from the last output."""
        if value is None:
            return None
        if self._last_value is not None and abs(value - self._last_value) < self._deadband:
            return self._last_value
        self._last_value = value
        return value


def _quantize(value: Any, decimals: int) -> float | None:
    """Round numeric values to a fixed precision; return None on invalid input."""
    if value is None:
        return None
    try:
        return round(float(value), decimals)
    except (TypeError, ValueError):
        return None


_temp_deadband = DeadbandFilter(0.2)
_pressure_deadband = DeadbandFilter(0.2)

WARNING_SEVERITY = {
    0: "Ignore",
    1: "Warning",
    2: "Error",
}


def _get_warning(data: dict[str, Any], key: str) -> dict[str, Any] | None:
    """Return warning information for a given warning key."""
    warnings = data.get("warn") or []

    for warning in warnings:
        if warning.get("k") == key:
            return warning

    return None


def _get_warning_state(data: dict[str, Any], key: str) -> str | None:
    """Return whether a warning is active."""
    warning = _get_warning(data, key)

    if warning is None:
        return None

    return "Active" if warning.get("a") else "Inactive"


def _get_warning_attrs(
    data: dict[str, Any],
    key: str,
) -> dict[str, Any]:
    """Return warning severity attributes."""
    warning = _get_warning(data, key)

    if warning is None:
        return {}

    severity = warning.get("l")

    return {
        "severity": WARNING_SEVERITY.get(severity, "Unknown"),
        "severity_level": severity,
    }


def _get_warning_icon(
    data: dict[str, Any],
    key: str,
    default_icon: str,
) -> str:
    """Return an icon based on warning state."""
    warning = _get_warning(data, key)

    if warning is None or not warning.get("a"):
        return default_icon

    if warning.get("l") == 2:
        return "mdi:alert-circle"

    return "mdi:alert"


SYSTEM_STATES = ["starting", "waiting", "ready", "updating", "autotuning", "mismatch", "error"]
LINK_TYPES = ["ble", "uart", "none"]
SCALE_SOURCES = ["hardware", "bluetooth", "estimation", "inactive"]
# Sources whose cw is a real weight reading ("inactive" means no weight is produced).
WEIGHT_SCALE_SOURCES = ("hardware", "bluetooth", "estimation")


_logged_unknown: set[tuple[str, str]] = set()


def _enum_value(value: Any, options: list[str], what: str) -> str | None:
    """Return value if it is a declared enum option; unknown values give None (debug-logged once)."""
    if value is None:
        return None
    if isinstance(value, str) and value in options:
        return value
    marker = (what, repr(value))
    if marker not in _logged_unknown:
        _logged_unknown.add(marker)
        _LOGGER.debug("Unknown %s value from firmware: %r", what, value)
    return None


def _current_weight_source(data: dict[str, Any]) -> str | None:
    """Return the validated scaleSource (None when absent, null or unknown)."""
    return _enum_value(data.get("scaleSource"), SCALE_SOURCES, "scale source")


def _current_weight(data: dict[str, Any]) -> float | None:
    """Return cw, the weight of the active scale source; None when no source produces a weight.

    Firmware with scaleSource: that field decides. Older firmware without it: only a connected
    BLE scale (bc) gives a weight, as before.
    """
    if "scaleSource" in data:
        if _current_weight_source(data) not in WEIGHT_SCALE_SOURCES:
            return None
    elif not data.get("bc"):
        return None
    return _quantize(data.get("cw"), 1)


def _to_int(value: Any) -> int | None:
    """Round numeric values to an integer; None on invalid input."""
    number = _quantize(value, 0)
    return None if number is None else int(number)


def _get_sys(data: dict[str, Any]) -> dict[str, Any]:
    """Return the system-state object (empty when absent or malformed)."""
    sys_state = data.get("sys")
    return sys_state if isinstance(sys_state, dict) else {}


def _get_system_state_attrs(data: dict[str, Any], _: GaggiMateCoordinator) -> dict[str, Any]:
    """Return the controller message and error code."""
    sys_state = _get_sys(data)
    attrs: dict[str, Any] = {}
    if sys_state.get("m") is not None:
        attrs["message"] = sys_state["m"]
    if sys_state.get("c") is not None:
        attrs["error_code"] = sys_state["c"]
    return attrs


def _get_link_rssi(data: dict[str, Any]) -> int | None:
    """RSSI is only meaningful on a BLE link (the firmware reports 0 otherwise)."""
    rssi = data.get("rssi")
    if data.get("lnk") != "ble" or not rssi:
        return None
    return _to_int(rssi)


def _get_link_latency(data: dict[str, Any]) -> int | None:
    """Latency is -1 until measured."""
    latency = _to_int(data.get("lat"))
    if latency is None or latency < 0:
        return None
    return latency


def _get_heater_power(data: dict[str, Any]) -> int | None:
    """Heater duty cycle in %; the web UI shows 0 in standby."""
    if data.get("m") == MachineMode.STANDBY:
        return 0
    return _to_int(data.get("hp"))


def _get_puck_resistance(data: dict[str, Any]) -> float | None:
    """Puck resistance is only valid inside (0, 100); the firmware sends 0 otherwise."""
    resistance = _quantize(data.get("pkr"), 2)
    if resistance is None or not 0 < resistance < 100:
        return None
    return resistance


def _get_target_flow(data: dict[str, Any]) -> float | None:
    """Target flow is 0 when no process is running."""
    flow = _quantize(data.get("tf"), 1)
    if not flow:
        return None
    return flow


def _get_target_steam_temp(data: dict[str, Any]) -> float | None:
    """Target steam temperature is 0 when the steam heater is off; that is not a reading."""
    temperature = _quantize(data.get("tst"), 1)
    if not temperature:
        return None
    return temperature


def _puck_metrics_supported(data: dict[str, Any]) -> bool:
    """The controller computes puck metrics only with pressure and dimming (cp and cd)."""
    return cap("cp")(data) and cap("cd")(data)


SENSORS: tuple[GaggiMateSensorEntityDescription, ...] = (
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_CURRENT_TEMP,
        name="Current Temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        icon=ICON_THERMOMETER,
        suggested_display_precision=1,
        value_fn=lambda data, _: _temp_deadband(_quantize(data.get("ct"), 1))
        if data.get("m") == MachineMode.STANDBY
        else _quantize(data.get("ct"), 1),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_TARGET_TEMP,
        name="Target Temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        icon="mdi:thermometer-auto",
        suggested_display_precision=1,
        value_fn=lambda data, _: _quantize(data.get("tt"), 1),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_STATUS,
        name="Status",
        value_fn=lambda data, _: _get_status(data),
        icon_fn=_get_status_icon,
        extra_attrs_fn=_get_status_attrs,
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_PROCESS_PHASE,
        name="Process Phase",
        icon="mdi:list-status",
        value_fn=lambda data, _: (data.get("process") or {}).get("l"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_MODE,
        name="Mode",
        value_fn=lambda data, _: _get_mode_name(data),
        icon_fn=lambda data, _: _get_mode_icon(data),
        extra_attrs_fn=lambda data, _: {"mode_id": data.get("m")} if data.get("m") is not None else {},
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_SELECTED_PROFILE,
        name="Selected Profile",
        icon="mdi:coffee",
        value_fn=lambda data, _: data.get("p"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_SCALE_CONNECTED,
        name="Scale Connection",
        icon=ICON_SCALE,
        value_fn=lambda data, _: _scale_connection(data),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_CURRENT_WEIGHT,
        name="Current Weight",
        device_class=SensorDeviceClass.WEIGHT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfMass.GRAMS,
        icon=ICON_SCALE,
        suggested_display_precision=1,
        value_fn=lambda data, _: _current_weight(data),
        extra_attrs_fn=lambda data, _: {"source": _current_weight_source(data)},
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_CURRENT_PRESSURE,
        name="Current Pressure",
        device_class=SensorDeviceClass.PRESSURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPressure.BAR,
        icon="mdi:gauge",
        suggested_display_precision=2,
        value_fn=lambda data, _: _pressure_deadband(_quantize(data.get("pr"), 2))
        if data.get("m") == MachineMode.STANDBY
        else _quantize(data.get("pr"), 2),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_TARGET_PRESSURE,
        name="Target Pressure",
        device_class=SensorDeviceClass.PRESSURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPressure.BAR,
        icon="mdi:gauge-full",
        suggested_display_precision=2,
        value_fn=lambda data, _: _quantize(data.get("pt"), 2),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_PUMP_FLOW,
        name="Pump Flow",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="mL/s",
        icon="mdi:water-pump",
        suggested_display_precision=1,
        value_fn=lambda data, _: _quantize(data.get("fl"), 1),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_TARGET_VOLUME,
        name="Target Shot Volume",
        device_class=SensorDeviceClass.WEIGHT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfMass.GRAMS,
        icon="mdi:cup-water",
        suggested_display_precision=1,
        value_fn=lambda data, _: _quantize(data.get("tw"), 1),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_SHOT_VOLUME_PROGRESS,
        name="Shot Volume Progress",
        device_class=SensorDeviceClass.WEIGHT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfMass.GRAMS,
        icon="mdi:chart-line",
        value_fn=lambda data, _: _shot_volume_progress(data),
        suggested_display_precision=1,
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_HW_MODEL,
        name="Hardware Model",
        icon="mdi:chip",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, coordinator: coordinator.ota_settings.get("hardware"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_SW_DISPLAY,
        name="Display Firmware Version",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, coordinator: coordinator.ota_settings.get("displayVersion"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_UPDATE_DISPLAY,
        name="Display Update Available",
        icon="mdi:update",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, coordinator: coordinator.ota_settings.get("displayUpdateAvailable"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_SW_CONTROLLER,
        name="Controller Firmware Version",
        icon="mdi:application-braces",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, coordinator: coordinator.ota_settings.get("controllerVersion"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_UPDATE_CONTROLLER,
        name="Controller Update Available",
        icon="mdi:update",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, coordinator: coordinator.ota_settings.get("controllerUpdateAvailable"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_LATEST_VERSION,
        name="Latest Software Version",
        icon="mdi:application-braces",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, coordinator: coordinator.ota_settings.get("latestVersion"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_WATER_LEVEL,
        name="Tank Level",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="%",
        icon=ICON_WATER,
        suggested_display_precision=0,
        value_fn=lambda data, _: _quantize(data.get("wl"), 0),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_TOF_DISTANCE,
        name="ToF Distance",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="mm",
        icon="mdi:arrow-collapse-down",
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
        value_fn=lambda data, _: _quantize(data.get("tof"), 0),
    ),
        GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_WARNING_WATER,
        name="Water Tank Low",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon=ICON_WATER,
        value_fn=lambda data, _: _get_warning_state(data, "water"),
        icon_fn=lambda data, _: _get_warning_icon(
            data, "water", ICON_WATER
        ),
        extra_attrs_fn=lambda data, _: _get_warning_attrs(data, "water"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_WARNING_TEMPERATURE,
        name="Temperature Not Stable",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon=ICON_THERMOMETER,
        value_fn=lambda data, _: _get_warning_state(data, "temperature"),
        icon_fn=lambda data, _: _get_warning_icon(
            data, "temperature", ICON_THERMOMETER
        ),
        extra_attrs_fn=lambda data, _: _get_warning_attrs(
            data, "temperature"
        ),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_WARNING_SWITCH,
        name="Steam Switch Left On",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:toggle-switch",
        value_fn=lambda data, _: _get_warning_state(data, "switch"),
        icon_fn=lambda data, _: _get_warning_icon(
            data, "switch", "mdi:toggle-switch"
        ),
        extra_attrs_fn=lambda data, _: _get_warning_attrs(data, "switch"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_WARNING_FLUSH,
        name="Flush Recommended",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon=ICON_WATER_SYNC,
        value_fn=lambda data, _: _get_warning_state(data, "flush"),
        icon_fn=lambda data, _: _get_warning_icon(
            data, "flush", ICON_WATER_SYNC
        ),
        extra_attrs_fn=lambda data, _: _get_warning_attrs(data, "flush"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_WARNING_SCALE_CONNECTED,
        name="Scale Not Connected",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:scale-off",
        value_fn=lambda data, _: _get_warning_state(
            data, "scaleConnected"
        ),
        icon_fn=lambda data, _: _get_warning_icon(
            data, "scaleConnected", "mdi:scale-off"
        ),
        extra_attrs_fn=lambda data, _: _get_warning_attrs(
            data, "scaleConnected"
        ),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_WARNING_SCALE_BATTERY,
        name="Scale Battery Low",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:battery",
        value_fn=lambda data, _: _get_warning_state(
            data, "scaleBattery"
        ),
        icon_fn=lambda data, _: _get_warning_icon(
            data, "scaleBattery", "mdi:battery"
        ),
        extra_attrs_fn=lambda data, _: _get_warning_attrs(
            data, "scaleBattery"
        ),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_SYSTEM_STATE,
        name="System State",
        device_class=SensorDeviceClass.ENUM,
        options=SYSTEM_STATES,
        icon="mdi:state-machine",
        value_fn=lambda data, _: _enum_value(_get_sys(data).get("s"), SYSTEM_STATES, "system state"),
        extra_attrs_fn=_get_system_state_attrs,
        supported_fn=has_key("sys"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_LINK_TYPE,
        name="Controller Link",
        device_class=SensorDeviceClass.ENUM,
        options=LINK_TYPES,
        icon="mdi:link-variant",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data, _: _enum_value(data.get("lnk"), LINK_TYPES, "link type"),
        supported_fn=has_key("lnk"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_LINK_RSSI,
        name="Controller Link RSSI",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data, _: _get_link_rssi(data),
        supported_fn=has_key("lnk"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_LINK_LATENCY,
        name="Controller Link Latency",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data, _: _get_link_latency(data),
        supported_fn=has_key("lat"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_LINK_RETRANSMITS,
        name="Controller Link Retransmits",
        state_class=SensorStateClass.TOTAL_INCREASING,
        icon="mdi:repeat",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data, _: _to_int(data.get("rtx")),
        supported_fn=has_key("rtx"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_SCALE_BATTERY,
        name="Scale Battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data, _: _to_int(data.get("sbat")),
        supported_fn=has_key("sbat"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_SCALE_SOURCE,
        name="Active Scale Source",
        device_class=SensorDeviceClass.ENUM,
        options=SCALE_SOURCES,
        icon=ICON_SCALE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data, _: _enum_value(data.get("scaleSource"), SCALE_SOURCES, "scale source"),
        supported_fn=has_key("scaleSource"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_WARNING_BACKFLUSH,
        name="Backflush Due",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon=ICON_WATER_SYNC,
        value_fn=lambda data, _: _get_warning_state(data, "backflush"),
        icon_fn=lambda data, _: _get_warning_icon(data, "backflush", ICON_WATER_SYNC),
        extra_attrs_fn=lambda data, _: _get_warning_attrs(data, "backflush"),
        supported_fn=has_warning_key("backflush"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_WARNING_DESCALING,
        name="Descaling Due",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:chemical-weapon",
        value_fn=lambda data, _: _get_warning_state(data, "descaling"),
        icon_fn=lambda data, _: _get_warning_icon(data, "descaling", "mdi:chemical-weapon"),
        extra_attrs_fn=lambda data, _: _get_warning_attrs(data, "descaling"),
        supported_fn=has_warning_key("descaling"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_HEATER_POWER,
        name="Heater Power",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        icon="mdi:fire",
        suggested_display_precision=0,
        value_fn=lambda data, _: _get_heater_power(data),
        supported_fn=has_key("hp"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_PUMP_POWER,
        name="Pump Power",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        icon="mdi:water-pump",
        suggested_display_precision=0,
        value_fn=lambda data, _: _to_int(data.get("pw")),
        supported_fn=has_key("pw"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_PUCK_RESISTANCE,
        name="Puck Resistance",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="s*sqrt(bar)/mL",
        icon="mdi:filter-variant",
        entity_registry_enabled_default=False,
        suggested_display_precision=2,
        value_fn=lambda data, _: _get_puck_resistance(data),
        supported_fn=lambda data: _puck_metrics_supported(data) and has_key("pkr")(data),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_PUCK_FLOW,
        name="Puck Flow",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="mL/s",
        icon="mdi:water-outline",
        suggested_display_precision=1,
        value_fn=lambda data, _: _quantize(data.get("pf"), 1),
        supported_fn=_puck_metrics_supported,
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_TARGET_FLOW,
        name="Target Flow",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="mL/s",
        icon="mdi:target",
        entity_registry_enabled_default=False,
        suggested_display_precision=1,
        value_fn=lambda data, _: _get_target_flow(data),
        supported_fn=cap("cd"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_WATER_PUMPED,
        name="Water Pumped",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="mL",
        icon="mdi:water-plus",
        suggested_display_precision=1,
        value_fn=lambda data, _: _quantize(data.get("wp"), 1),
        supported_fn=lambda data: _puck_metrics_supported(data) and has_key("wp")(data),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_STEAM_TEMPERATURE,
        name="Steam Temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        icon="mdi:thermometer-water",
        suggested_display_precision=1,
        value_fn=lambda data, _: _quantize(data.get("cst"), 1),
        supported_fn=cap("db"),
    ),
    GaggiMateSensorEntityDescription(
        key=UNIQUE_ID_TARGET_STEAM_TEMPERATURE,
        name="Target Steam Temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        icon="mdi:thermometer-auto",
        suggested_display_precision=1,
        value_fn=lambda data, _: _get_target_steam_temp(data),
        supported_fn=cap("db"),
    ),
)
