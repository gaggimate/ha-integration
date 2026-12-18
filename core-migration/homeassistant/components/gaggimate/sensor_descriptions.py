"""Sensor descriptions for GaggiMate telemetry."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass as Class,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfLength,
    UnitOfMass,
    UnitOfPressure,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
    UnitOfVolumeFlowRate,
)

from .coordinator import GaggiMateCoordinator

type Value = float | str | None
type Reading = Callable[[GaggiMateCoordinator], Value]
type Attributes = Callable[[GaggiMateCoordinator], Mapping[str, object]]


@dataclass(frozen=True, kw_only=True)
class GaggiMateSensorDescription(SensorEntityDescription):
    """Describe a typed machine measurement or status."""

    read: Reading
    supported: Callable[[GaggiMateCoordinator], bool] | None = None
    attributes: Attributes | None = None


def _measurement(
    key: str,
    read: Reading,
    unit: str,
    device_class: Class | None = None,
    *,
    supported: Callable[[GaggiMateCoordinator], bool] | None = None,
    enabled: bool = True,
    diagnostic: bool = False,
    translation_key: str | None = None,
    attributes: Attributes | None = None,
) -> GaggiMateSensorDescription:
    return GaggiMateSensorDescription(
        key=key,
        translation_key=translation_key or key,
        read=read,
        native_unit_of_measurement=unit,
        device_class=device_class,
        state_class=SensorStateClass.MEASUREMENT,
        supported=supported,
        entity_registry_enabled_default=enabled,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None,
        attributes=attributes,
    )


def _status(
    key: str,
    read: Reading,
    *,
    options: list[str] | None = None,
    diagnostic: bool = False,
    attributes: Attributes | None = None,
    always: bool = False,
) -> GaggiMateSensorDescription:
    return GaggiMateSensorDescription(
        key=key,
        translation_key=key,
        read=read,
        supported=(lambda _: True) if always else None,
        options=options,
        device_class=Class.ENUM if options else None,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None,
        attributes=attributes,
    )


_CELSIUS = UnitOfTemperature.CELSIUS
_FLOW = UnitOfVolumeFlowRate.MILLILITERS_PER_SECOND
_MODES = ["standby", "brew", "steam", "hot_water", "grind"]
_SYSTEM_STATES = [
    "starting",
    "waiting",
    "ready",
    "updating",
    "autotuning",
    "mismatch",
    "error",
]


def _mode(coordinator: GaggiMateCoordinator) -> str | None:
    mode = coordinator.state.mode
    return _MODES[mode] if mode is not None else None


def _scale_connection(coordinator: GaggiMateCoordinator) -> str | None:
    connected = coordinator.state.scale_connected
    if connected is None:
        return None
    return "connected" if connected else "disconnected"


def _warning(key: str, firmware_key: str) -> GaggiMateSensorDescription:
    def read(coordinator: GaggiMateCoordinator) -> str | None:
        active = next(
            (
                warning.active
                for warning in coordinator.state.warnings
                if warning.key == firmware_key and warning.active is not None
            ),
            None,
        )
        if active is None:
            return None
        return "active" if active else "inactive"

    def attributes(coordinator: GaggiMateCoordinator) -> Mapping[str, object]:
        for warning in coordinator.state.warnings:
            if warning.key == firmware_key and warning.level is not None:
                return {"severity_level": warning.level}
        return {}

    return _status(
        key,
        read,
        options=["active", "inactive"],
        diagnostic=True,
        attributes=attributes,
    )


# A binary_sensor cannot reuse a sensor registry entry or its entity_id.
LEGACY_SENSORS = (
    _status(
        "display_software_update",
        lambda c: c.snapshot.firmware.display_update_available,
        diagnostic=True,
        always=True,
    ),
    _status(
        "controller_software_update",
        lambda c: c.snapshot.firmware.controller_update_available,
        diagnostic=True,
        always=True,
    ),
)

SENSORS = (
    _measurement(
        "temperature_c",
        lambda c: c.data.temperature_c,
        _CELSIUS,
        Class.TEMPERATURE,
        translation_key="temperature",
    ),
    _measurement(
        "pressure_bar",
        lambda c: c.data.pressure_bar if c.data.pressure_supported is True else None,
        UnitOfPressure.BAR,
        Class.PRESSURE,
        supported=lambda c: c.data.pressure_supported is True,
        enabled=False,
        translation_key="pressure",
    ),
    _measurement(
        "target_temperature",
        lambda c: c.state.target_temperature_c,
        _CELSIUS,
        Class.TEMPERATURE,
    ),
    _measurement(
        "target_pressure",
        lambda c: c.state.target_pressure_bar,
        UnitOfPressure.BAR,
        Class.PRESSURE,
        supported=lambda c: c.data.pressure_supported is True,
        enabled=False,
    ),
    _measurement(
        "pump_flow",
        lambda c: c.state.pump_flow_ml_s,
        _FLOW,
        Class.VOLUME_FLOW_RATE,
        enabled=False,
    ),
    _measurement(
        "heater_power", lambda c: c.state.heater_power, PERCENTAGE, enabled=False
    ),
    _measurement("pump_power", lambda c: c.state.pump_power, PERCENTAGE, enabled=False),
    _measurement(
        "puck_resistance", lambda c: c.state.puck_resistance, "s·√bar/mL", enabled=False
    ),
    _measurement(
        "puck_flow",
        lambda c: c.state.puck_flow_ml_s,
        _FLOW,
        Class.VOLUME_FLOW_RATE,
        enabled=False,
    ),
    _measurement(
        "target_flow",
        lambda c: c.state.target_flow_ml_s,
        _FLOW,
        Class.VOLUME_FLOW_RATE,
        enabled=False,
    ),
    _measurement(
        "water_pumped",
        lambda c: c.state.water_pumped_ml,
        UnitOfVolume.MILLILITERS,
        Class.VOLUME,
        enabled=False,
    ),
    _measurement(
        "steam_temperature",
        lambda c: c.state.steam_temperature_c,
        _CELSIUS,
        Class.TEMPERATURE,
        supported=lambda c: c.state.dual_boiler is True,
    ),
    _measurement(
        "target_steam_temperature",
        lambda c: c.state.target_steam_temperature_c,
        _CELSIUS,
        Class.TEMPERATURE,
        supported=lambda c: c.state.dual_boiler is True,
    ),
    _measurement(
        "target_shot_volume",
        lambda c: c.state.shot_target_g,
        UnitOfMass.GRAMS,
        Class.WEIGHT,
    ),
    _measurement(
        "shot_volume_progress",
        lambda c: c.state.shot_progress_g,
        UnitOfMass.GRAMS,
        Class.WEIGHT,
        enabled=False,
    ),
    _measurement(
        "current_weight",
        lambda c: c.state.weight_g,
        UnitOfMass.GRAMS,
        Class.WEIGHT,
        enabled=False,
        attributes=lambda c: {"source": c.state.scale_source},
    ),
    _measurement("tank_level", lambda c: c.state.tank_level, PERCENTAGE),
    _measurement(
        "tof_distance",
        lambda c: c.state.tank_distance_mm,
        UnitOfLength.MILLIMETERS,
        Class.DISTANCE,
        diagnostic=True,
        enabled=False,
    ),
    _measurement(
        "scale_battery",
        lambda c: c.state.scale_battery,
        PERCENTAGE,
        Class.BATTERY,
        diagnostic=True,
    ),
    _measurement(
        "link_rssi",
        lambda c: c.state.link_rssi,
        SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        Class.SIGNAL_STRENGTH,
        supported=lambda c: c.state.link_type == "ble",
        diagnostic=True,
        enabled=False,
    ),
    _measurement(
        "link_latency",
        lambda c: c.state.link_latency_ms,
        UnitOfTime.MILLISECONDS,
        Class.DURATION,
        diagnostic=True,
        enabled=False,
    ),
    _measurement(
        "link_retransmits",
        lambda c: c.state.link_retransmits,
        "",
        diagnostic=True,
        enabled=False,
    ),
    _status(
        "mode", _mode, options=_MODES, attributes=lambda c: {"mode_id": c.state.mode}
    ),
    _status(
        "status",
        lambda c: c.state.activity,
        options=["idle", "brewing", "steaming", "grinding", "pouring_water"],
        attributes=lambda c: {"elapsed_seconds": c.state.elapsed_seconds},
    ),
    _status("process_phase", lambda c: c.state.process_phase, always=True),
    _status("selected_profile", lambda c: c.state.selected_profile),
    _status(
        "scale_connection", _scale_connection, options=["connected", "disconnected"]
    ),
    _status(
        "system_state",
        lambda c: (
            c.state.system_state if c.state.system_state in _SYSTEM_STATES else None
        ),
        options=_SYSTEM_STATES,
        diagnostic=True,
        attributes=lambda c: {
            "message": c.state.system_message,
            "error_code": c.state.error_code,
        },
    ),
    _status(
        "link_type",
        lambda c: c.state.link_type,
        options=["ble", "uart", "none"],
        diagnostic=True,
    ),
    _status(
        "scale_source",
        lambda c: c.state.scale_source,
        options=["hardware", "bluetooth", "estimation", "inactive"],
        diagnostic=True,
    ),
    _status("hardware_model", lambda c: c.device_metadata.model, diagnostic=True),
    _status(
        "software_display_version",
        lambda c: c.device_metadata.display_version,
        diagnostic=True,
    ),
    _status(
        "software_controller_version",
        lambda c: c.device_metadata.controller_version,
        diagnostic=True,
    ),
    _status(
        "latest_software_version",
        lambda c: c.snapshot.firmware.latest_version,
        diagnostic=True,
        always=True,
    ),
    _warning("warning_water", "water"),
    _warning("warning_temperature", "temperature"),
    _warning("warning_switch", "switch"),
    _warning("warning_flush", "flush"),
    _warning("warning_scale_connected", "scaleConnected"),
    _warning("warning_scale_battery", "scaleBattery"),
    _warning("warning_backflush", "backflush"),
    _warning("warning_descaling", "descaling"),
)
