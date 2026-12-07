"""Identifier stability baseline (chg004 step 1).

A literal table of all 77 entities a fully capable synthetic machine creates: entity ID, unique ID
(without the ``<host>_`` prefix), registry ``disabled_by`` and, for enabled entities, the state and the
attributes (without ``friendly_name``). The values are written out by hand on purpose and are NOT derived
from the code under test, so any change of an identifier, state value, attribute key, select option or
event type fails here. Display names (friendly_name / original_name) are deliberately not pinned: they may
become translatable. Disabled entities are checked in the registry only (no state exists).
"""
from __future__ import annotations

from typing import Any, NamedTuple

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import SetupIntegration
from .fake_server import FakeGaggiMate
from .test_documented_entities import _synthetic_full_frames


class E(NamedTuple):
    entity_id: str
    unique_suffix: str
    state: str | None = None
    attributes: dict[str, Any] | None = None
    disabled: bool = False


# Update entities: only the identity-relevant attributes are pinned (the rest is HA-generated).
TABLE: list[E] = [
    E("binary_sensor.gaggimate_test_brew_confirmation_pending", "brew_confirm_pending", "off", {'warnings': [], 'icon': 'mdi:coffee-maker-outline'}),
    E("binary_sensor.gaggimate_test_controller_error", "controller_error", "off", {'device_class': 'problem'}),
    E("binary_sensor.gaggimate_test_steam_boiler_low", "steam_boiler_low", "off", {'device_class': 'problem'}),
    E("binary_sensor.gaggimate_test_tank_level_low", "tank_level_low", "off", {'device_class': 'problem'}),
    E("binary_sensor.gaggimate_test_update_available", "update_available", "off", {'device_class': 'update'}),
    E("button.gaggimate_test_cancel_brew_confirmation", "brew_confirm_cancel", "unavailable", {'icon': 'mdi:coffee-maker-off'}),
    E("button.gaggimate_test_check_for_updates", "check_for_updates", "unknown", {'icon': 'mdi:cloud-search-outline'}),
    E("button.gaggimate_test_clear_process", "process_clear", "unknown", {'icon': 'mdi:broom'}),
    E("button.gaggimate_test_confirm_brew", "brew_confirm", "unavailable", {'icon': 'mdi:coffee-maker-check'}),
    E("button.gaggimate_test_flush", "flush", "unknown", {'icon': 'mdi:water-pump'}),
    E("button.gaggimate_test_flush_stop", "flush_stop", "unknown", {'icon': 'mdi:water-pump-off'}),
    E("button.gaggimate_test_mark_backflush_done", "backflush_complete", "unknown", {'icon': 'mdi:check-circle-outline'}),
    E("button.gaggimate_test_mark_descaling_done", "descaling_complete", "unknown", {'icon': 'mdi:check-circle-outline'}),
    E("button.gaggimate_test_start_backflush", "backflush_start", disabled=True),
    E("button.gaggimate_test_start_brew", "brew_start", "unknown", {'icon': 'mdi:coffee'}),
    E("button.gaggimate_test_start_descaling", "descaling_start", disabled=True),
    E("button.gaggimate_test_stop_brew", "brew_stop", "unknown", {'icon': 'mdi:stop'}),
    E("button.gaggimate_test_tare_scale", "tare_scale", "unknown", {'icon': 'mdi:scale-balance'}),
    E("event.gaggimate_test_machine_events", "machine_events", "unknown", {'event_types': ['scale_disconnected', 'autotune_result', 'autotune_failed'], 'event_type': None, 'icon': 'mdi:bell-ring-outline'}),
    E("event.gaggimate_test_shot_events", "shot_events", "unknown", {'event_types': ['shot_saved', 'shot_finished'], 'event_type': None, 'icon': 'mdi:coffee'}),
    E("number.gaggimate_test_grind_target_duration", "grind_target_duration", "25.0", {'min': 5, 'max': 300, 'step': 1, 'mode': 'box', 'unit_of_measurement': 's', 'device_class': 'duration', 'icon': 'mdi:timer-cog-outline'}),
    E("number.gaggimate_test_grind_target_weight", "grind_target_weight", "unavailable", {'min': 5.0, 'max': 250.0, 'step': 0.5, 'mode': 'box', 'unit_of_measurement': 'g', 'device_class': 'weight', 'icon': 'mdi:scale'}),
    E("number.gaggimate_test_target_temperature_setpoint", "target_temperature_setpoint", "93.0", {'min': 0, 'max': 160, 'step': 1, 'mode': 'box', 'unit_of_measurement': '°C', 'device_class': 'temperature', 'icon': 'mdi:thermometer'}),
    E("select.gaggimate_test_mode", "mode_select", "Brew", {'options': ['Standby', 'Brew', 'Grind'], 'icon': 'mdi:coffee-maker'}),
    E("select.gaggimate_test_profile", "profile_select", "Default", {'options': ['Default', 'Flush Utility', 'Lever Style'], 'icon': 'mdi:coffee'}),
    E("select.gaggimate_test_update_channel", "update_channel", "Stable", {'options': ['Stable', 'Nightly'], 'icon': 'mdi:source-branch'}),
    E("sensor.gaggimate_test_active_scale_source", "scale_source", "inactive", {'options': ['hardware', 'bluetooth', 'estimation', 'inactive'], 'device_class': 'enum', 'icon': 'mdi:scale'}),
    E("sensor.gaggimate_test_backflush_due", "warning_backflush", "Inactive", {'severity': 'Warning', 'severity_level': 1, 'icon': 'mdi:water-sync'}),
    E("sensor.gaggimate_test_controller_firmware_version", "software_controller_version", "v1.7.0", {'icon': 'mdi:application-braces'}),
    E("sensor.gaggimate_test_controller_link", "link_type", "ble", {'options': ['ble', 'uart', 'none'], 'device_class': 'enum', 'icon': 'mdi:link-variant'}),
    E("sensor.gaggimate_test_controller_link_latency", "link_latency", disabled=True),
    E("sensor.gaggimate_test_controller_link_retransmits", "link_retransmits", disabled=True),
    E("sensor.gaggimate_test_controller_link_rssi", "link_rssi", disabled=True),
    E("sensor.gaggimate_test_controller_update_available", "controller_software_update", "False", {'icon': 'mdi:update'}),
    E("sensor.gaggimate_test_current_pressure", "current_pressure", "0.02", {'state_class': 'measurement', 'unit_of_measurement': 'bar', 'device_class': 'pressure', 'icon': 'mdi:gauge'}),
    E("sensor.gaggimate_test_current_temperature", "current_temperature", "93.4", {'state_class': 'measurement', 'unit_of_measurement': '°C', 'device_class': 'temperature', 'icon': 'mdi:thermometer'}),
    E("sensor.gaggimate_test_current_weight", "current_weight", "unknown", {'state_class': 'measurement', 'source': 'inactive', 'unit_of_measurement': 'g', 'device_class': 'weight', 'icon': 'mdi:scale'}),
    E("sensor.gaggimate_test_descaling_due", "warning_descaling", "Inactive", {'severity': 'Warning', 'severity_level': 1, 'icon': 'mdi:chemical-weapon'}),
    E("sensor.gaggimate_test_display_firmware_version", "software_display_version", "v1.7.0", {}),
    E("sensor.gaggimate_test_display_update_available", "display_software_update", "False", {'icon': 'mdi:update'}),
    E("sensor.gaggimate_test_flush_recommended", "warning_flush", "Inactive", {'severity': 'Warning', 'severity_level': 1, 'icon': 'mdi:water-sync'}),
    E("sensor.gaggimate_test_hardware_model", "hardware_model", "GaggiMate Pro", {'icon': 'mdi:chip'}),
    E("sensor.gaggimate_test_heater_power", "heater_power", "12", {'state_class': 'measurement', 'unit_of_measurement': '%', 'icon': 'mdi:fire'}),
    E("sensor.gaggimate_test_latest_software_version", "latest_software_version", "v1.7.0", {'icon': 'mdi:application-braces'}),
    E("sensor.gaggimate_test_mode", "mode", "Brew", {'mode_id': 1, 'icon': 'mdi:coffee'}),
    E("sensor.gaggimate_test_process_phase", "process_phase", "unknown", {'icon': 'mdi:list-status'}),
    E("sensor.gaggimate_test_puck_flow", "puck_flow", "0.0", {'state_class': 'measurement', 'unit_of_measurement': 'mL/s', 'icon': 'mdi:water-outline'}),
    E("sensor.gaggimate_test_puck_resistance", "puck_resistance", disabled=True),
    E("sensor.gaggimate_test_pump_flow", "pump_flow", "0.0", {'state_class': 'measurement', 'unit_of_measurement': 'mL/s', 'icon': 'mdi:water-pump'}),
    E("sensor.gaggimate_test_pump_power", "pump_power", "0", {'state_class': 'measurement', 'unit_of_measurement': '%', 'icon': 'mdi:water-pump'}),
    E("sensor.gaggimate_test_scale_battery", "scale_battery", "80", {'state_class': 'measurement', 'unit_of_measurement': '%', 'device_class': 'battery'}),
    E("sensor.gaggimate_test_scale_battery_low", "warning_scale_battery", "Inactive", {'severity': 'Warning', 'severity_level': 1, 'icon': 'mdi:battery'}),
    E("sensor.gaggimate_test_scale_connection", "scale_connection_status", "Disconnected", {'icon': 'mdi:scale'}),
    E("sensor.gaggimate_test_scale_not_connected", "warning_scale_connected", "Inactive", {'severity': 'Warning', 'severity_level': 1, 'icon': 'mdi:scale-off'}),
    E("sensor.gaggimate_test_selected_profile", "selected_profile", "Default", {'icon': 'mdi:coffee'}),
    E("sensor.gaggimate_test_shot_volume_progress", "shot_volume_progress", "unknown", {'state_class': 'measurement', 'unit_of_measurement': 'g', 'device_class': 'weight', 'icon': 'mdi:chart-line'}),
    E("sensor.gaggimate_test_status", "status", "Idle", {'icon': 'mdi:coffee-maker-outline'}),
    E("sensor.gaggimate_test_steam_switch_left_on", "warning_switch", "Inactive", {'severity': 'Warning', 'severity_level': 1, 'icon': 'mdi:toggle-switch'}),
    E("sensor.gaggimate_test_steam_temperature", "steam_temperature", "125.3", {'state_class': 'measurement', 'unit_of_measurement': '°C', 'device_class': 'temperature', 'icon': 'mdi:thermometer-water'}),
    E("sensor.gaggimate_test_system_state", "system_state", "ready", {'options': ['starting', 'waiting', 'ready', 'updating', 'autotuning', 'mismatch', 'error'], 'message': '', 'error_code': 0, 'device_class': 'enum', 'icon': 'mdi:state-machine'}),
    E("sensor.gaggimate_test_tank_level", "water_level", "100.0", {'state_class': 'measurement', 'unit_of_measurement': '%', 'icon': 'mdi:water'}),
    E("sensor.gaggimate_test_target_flow", "target_flow", disabled=True),
    E("sensor.gaggimate_test_target_pressure", "target_pressure", "0.0", {'state_class': 'measurement', 'unit_of_measurement': 'bar', 'device_class': 'pressure', 'icon': 'mdi:gauge-full'}),
    E("sensor.gaggimate_test_target_shot_volume", "target_shot_volume", "0.0", {'state_class': 'measurement', 'unit_of_measurement': 'g', 'device_class': 'weight', 'icon': 'mdi:cup-water'}),
    E("sensor.gaggimate_test_target_steam_temperature", "target_steam_temperature", "145.0", {'state_class': 'measurement', 'unit_of_measurement': '°C', 'device_class': 'temperature', 'icon': 'mdi:thermometer-auto'}),
    E("sensor.gaggimate_test_target_temperature", "target_temperature", "93.0", {'state_class': 'measurement', 'unit_of_measurement': '°C', 'device_class': 'temperature', 'icon': 'mdi:thermometer-auto'}),
    E("sensor.gaggimate_test_temperature_not_stable", "warning_temperature", "Inactive", {'severity': 'Warning', 'severity_level': 1, 'icon': 'mdi:thermometer'}),
    E("sensor.gaggimate_test_tof_distance", "tof_distance", "0.0", {'state_class': 'measurement', 'unit_of_measurement': 'mm', 'icon': 'mdi:arrow-collapse-down'}),
    E("sensor.gaggimate_test_water_pumped", "water_pumped", "0.0", {'state_class': 'measurement', 'unit_of_measurement': 'mL', 'icon': 'mdi:water-plus'}),
    E("sensor.gaggimate_test_water_tank_low", "warning_water", "Inactive", {'severity': 'Warning', 'severity_level': 1, 'icon': 'mdi:water'}),
    E("switch.gaggimate_test_grind", "grind", "off", {'icon': 'mdi:grain'}),
    E("switch.gaggimate_test_grind_by_weight", "grind_by_weight", "off", {'icon': 'mdi:scale'}),
    E("switch.gaggimate_test_machine_active", "power", "on", {'icon': 'mdi:power'}),
    E("switch.gaggimate_test_steam_heater", "steam_heater", "off", {'icon': 'mdi:kettle-steam'}),
    E("update.gaggimate_test_controller_firmware_update", "controller_firmware_update", "off", {'installed_version': 'v1.7.0', 'latest_version': 'v1.7.0', 'in_progress': False, 'device_class': 'firmware', 'supported_features': 5}),
    E("update.gaggimate_test_display_and_controller_firmware_update", "firmware_update", "off", {'installed_version': 'v1.7.0', 'latest_version': 'v1.7.0', 'in_progress': False, 'device_class': 'firmware', 'supported_features': 5}),
    E("update.gaggimate_test_display_firmware_update", "display_firmware_update", "off", {'installed_version': 'v1.7.0', 'latest_version': 'v1.7.0', 'in_progress': False, 'device_class': 'firmware', 'supported_features': 5}),
]

# unique ID suffix -> (entity_category, original_device_class); entities not listed have (None, None).
CATEGORY_AND_CLASS: dict[str, tuple[str | None, str | None]] = {
    "check_for_updates": ("config", None),
    "controller_error": ("diagnostic", "problem"),
    "controller_firmware_update": (None, "firmware"),
    "controller_software_update": ("diagnostic", None),
    "current_pressure": (None, "pressure"),
    "current_temperature": (None, "temperature"),
    "current_weight": (None, "weight"),
    "display_firmware_update": (None, "firmware"),
    "display_software_update": ("diagnostic", None),
    "firmware_update": (None, "firmware"),
    "grind_target_duration": (None, "duration"),
    "grind_target_weight": (None, "weight"),
    "hardware_model": ("diagnostic", None),
    "latest_software_version": ("diagnostic", None),
    "link_latency": ("diagnostic", "duration"),
    "link_retransmits": ("diagnostic", None),
    "link_rssi": ("diagnostic", "signal_strength"),
    "link_type": ("diagnostic", "enum"),
    "scale_battery": ("diagnostic", "battery"),
    "scale_source": ("diagnostic", "enum"),
    "shot_volume_progress": (None, "weight"),
    "software_controller_version": ("diagnostic", None),
    "software_display_version": ("diagnostic", None),
    "steam_boiler_low": (None, "problem"),
    "steam_temperature": (None, "temperature"),
    "system_state": (None, "enum"),
    "tank_level_low": (None, "problem"),
    "target_pressure": (None, "pressure"),
    "target_shot_volume": (None, "weight"),
    "target_steam_temperature": (None, "temperature"),
    "target_temperature": (None, "temperature"),
    "target_temperature_setpoint": (None, "temperature"),
    "tof_distance": ("diagnostic", None),
    "update_available": ("diagnostic", "update"),
    "update_channel": ("config", None),
    "warning_backflush": ("diagnostic", None),
    "warning_descaling": ("diagnostic", None),
    "warning_flush": ("diagnostic", None),
    "warning_scale_battery": ("diagnostic", None),
    "warning_scale_connected": ("diagnostic", None),
    "warning_switch": ("diagnostic", None),
    "warning_temperature": ("diagnostic", None),
    "warning_water": ("diagnostic", None),
}


def test_table_is_complete_and_unique() -> None:
    assert len(TABLE) == 77
    assert len({e.entity_id for e in TABLE}) == 77
    assert len({e.unique_suffix for e in TABLE}) == 77
    assert sum(e.disabled for e in TABLE) == 7


def collect_problems(hass: HomeAssistant, entry_id: str, host: str) -> list[str]:
    """Compare the registry and states of the config entry with TABLE; return the differences."""
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, entry_id)
    by_id = {entry.entity_id: entry for entry in entries}
    problems: list[str] = []
    if sorted(by_id) != sorted(e.entity_id for e in TABLE):
        problems.append(f"entity ID set differs: {sorted(set(by_id) ^ {e.entity_id for e in TABLE})}")
    for expected in TABLE:
        entry = by_id.get(expected.entity_id)
        if entry is None:
            continue
        if entry.unique_id != f"{host}_{expected.unique_suffix}":
            problems.append(f"{expected.entity_id}: unique_id {entry.unique_id!r}")
        if entry.domain != expected.entity_id.split(".")[0]:
            problems.append(f"{expected.entity_id}: domain {entry.domain!r}")
        category = entry.entity_category.value if entry.entity_category else None
        device_class = str(entry.original_device_class) if entry.original_device_class else None
        if (category, device_class) != CATEGORY_AND_CLASS.get(expected.unique_suffix, (None, None)):
            problems.append(f"{expected.entity_id}: category/device class {(category, device_class)!r}")
        if expected.disabled:
            if entry.disabled_by is not er.RegistryEntryDisabler.INTEGRATION:
                problems.append(f"{expected.entity_id}: disabled_by {entry.disabled_by!r}")
            if hass.states.get(expected.entity_id) is not None:
                problems.append(f"{expected.entity_id}: disabled entity has a state")
            continue
        if entry.disabled_by is not None:
            problems.append(f"{expected.entity_id}: unexpectedly disabled_by {entry.disabled_by!r}")
        state = hass.states.get(expected.entity_id)
        if state is None:
            problems.append(f"{expected.entity_id}: no state")
            continue
        if state.state != expected.state:
            problems.append(f"{expected.entity_id}: state {state.state!r} != {expected.state!r}")
        attributes = {k: v for k, v in state.attributes.items() if k != "friendly_name"}
        if expected.entity_id.startswith("update."):
            attributes = {k: attributes.get(k) for k in expected.attributes}
        if attributes != expected.attributes:
            problems.append(f"{expected.entity_id}: attributes {attributes!r} != {expected.attributes!r}")
    return problems


async def test_identifiers_states_and_attributes_are_stable(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    """Entity IDs, unique IDs, disabled flags, categories, device classes, states and attributes equal the table."""
    fake_gaggimate.state, fake_gaggimate.telemetry = _synthetic_full_frames()
    await setup_integration()
    problems = collect_problems(hass, mock_config_entry.entry_id, fake_gaggimate.host)
    assert not problems, "; ".join(problems)
