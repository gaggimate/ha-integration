"""Decode the machine's status fields into typed values."""

from dataclasses import dataclass
from math import isfinite
from typing import cast


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if isfinite(number) else None


def _integer(value: object) -> int | None:
    return value if type(value) is int else None


def _flag(value: object) -> bool | None:
    if isinstance(value, bool) or (type(value) is int and value in (0, 1)):
        return bool(value)
    return None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _object(value: object) -> dict[str, object]:
    return cast(dict[str, object], value) if isinstance(value, dict) else {}


@dataclass(frozen=True, slots=True)
class MachineWarning:
    """A firmware warning and its reported severity."""

    key: str
    active: bool | None
    level: int | None


def decode_warnings(value: object) -> tuple[MachineWarning, ...]:
    """Decode known parts of the firmware warning records."""
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(
        MachineWarning(key, _flag(item.get("a")), _integer(item.get("l")))
        for raw in cast(list[object] | tuple[object, ...], value)
        if (item := _object(raw)) and (key := _text(item.get("k")))
    )


@dataclass(frozen=True, slots=True)
class MachineDetails:
    """Typed controls, capabilities and auxiliary readings from a snapshot."""

    mode: int | None
    ready: bool | None
    dual_boiler: bool | None
    hardware_scale: bool | None
    steam_active: bool | None
    grinding: bool | None
    grind_by_weight: bool | None
    grind_duration_s: float | None
    grind_weight_g: float | None
    target_temperature_c: float | None
    selected_profile_id: str | None
    selected_profile: str | None
    volumetric_available: bool | None
    target_pressure_bar: float | None
    pump_flow_ml_s: float | None
    heater_power: float | None
    pump_power: float | None
    puck_resistance: float | None
    puck_flow_ml_s: float | None
    target_flow_ml_s: float | None
    water_pumped_ml: float | None
    steam_temperature_c: float | None
    target_steam_temperature_c: float | None
    activity: str | None
    process_phase: str | None
    elapsed_seconds: float | None
    shot_target_g: float | None
    shot_progress_g: float | None
    scale_connected: bool | None
    scale_source: str | None
    weight_g: float | None
    scale_battery: int | None
    tank_level: float | None
    tank_distance_mm: float | None
    tank_level_supported: bool | None
    steam_level_supported: bool | None
    tank_low: bool | None
    steam_boiler_low: bool | None
    system_state: str | None
    system_message: str | None
    error_code: int | None
    controller_error: bool | None
    link_type: str | None
    link_rssi: int | None
    link_latency_ms: int | None
    link_retransmits: int | None
    update_available: bool | None
    warnings: tuple[MachineWarning, ...]


def _activity(mode: int | None, grinding: bool | None, process: dict[str, object]) -> str | None:
    active = _flag(process.get("a"))
    phase = process.get("s")
    if grinding or (active and phase == "grind"):
        return "grinding"
    if active:
        if mode == 2:
            return "steaming"
        if mode == 3:
            return "pouring_water"
        if phase in ("brew", "infusion"):
            return "brewing"
    return "idle" if mode is not None else None


def _scale_reading(
    fields: dict[str, object], connected: bool | None
) -> tuple[str | None, float | None]:
    source = _text(fields.get("scaleSource"))
    if source in ("hardware", "bluetooth", "estimation"):
        return source, _number(fields.get("cw"))
    if source == "inactive":
        return source, None
    if "scaleSource" not in fields and connected:
        return None, _number(fields.get("cw"))
    return None, None


def _controller_error(state: str | None, code: int | None) -> bool | None:
    if state is None and code is None:
        return None
    return bool(code) or state in ("error", "mismatch")


def _seconds(value: object) -> float | None:
    milliseconds = _number(value)
    return milliseconds / 1000 if milliseconds is not None else None


def _puck_resistance(value: object) -> float | None:
    resistance = _number(value)
    return resistance if resistance is not None and 0 < resistance < 100 else None


def _link_metrics(fields: dict[str, object]) -> tuple[str | None, int | None, int | None]:
    link = _text(fields.get("lnk"))
    latency = _integer(fields.get("lat"))
    return (
        link if link in ("ble", "uart", "none") else None,
        (_integer(fields.get("rssi")) or None) if link == "ble" else None,
        latency if latency is not None and latency >= 0 else None,
    )


def decode_machine_details(fields: dict[str, object]) -> MachineDetails:
    """Normalize wire values and suppress firmware sentinel measurements."""
    mode = _integer(fields.get("m"))
    mode = mode if mode in range(5) else None
    system = _object(fields.get("sys"))
    system_state = _text(system.get("s"))
    error_code = _integer(system.get("c"))
    process = _object(fields.get("process"))
    grinding = _flag(_integer(fields.get("gact")))
    connected = _flag(fields.get("bc"))
    source, weight = _scale_reading(fields, connected)
    link, rssi, latency = _link_metrics(fields)
    dimming = _flag(fields.get("cd"))
    puck = fields if dimming and _flag(fields.get("cp")) else {}
    dual_boiler = _flag(fields.get("db"))
    steam = fields if dual_boiler else {}
    tank_ok = _flag(fields.get("tlo"))
    battery = _integer(fields.get("sbat"))
    return MachineDetails(
        mode=mode,
        ready=system_state == "ready" if system_state else None,
        dual_boiler=dual_boiler,
        hardware_scale=_flag(fields.get("hs")),
        steam_active=_flag(fields.get("sa")),
        grinding=grinding,
        grind_by_weight=_flag(_integer(fields.get("gt"))),
        grind_duration_s=_seconds(fields.get("gtd")),
        grind_weight_g=_number(fields.get("gtv")),
        target_temperature_c=_number(fields.get("tt")),
        selected_profile_id=_text(fields.get("puid")),
        selected_profile=_text(fields.get("p")),
        volumetric_available=_flag(fields.get("bta")),
        target_pressure_bar=_number(fields.get("pt")),
        pump_flow_ml_s=_number(fields.get("fl")),
        heater_power=0 if mode == 0 else _number(fields.get("hp")),
        pump_power=_number(fields.get("pw")),
        puck_resistance=_puck_resistance(puck.get("pkr")),
        puck_flow_ml_s=_number(puck.get("pf")),
        target_flow_ml_s=(_number(fields.get("tf")) or None) if dimming else None,
        water_pumped_ml=_number(puck.get("wp")),
        steam_temperature_c=_number(steam.get("cst")),
        target_steam_temperature_c=_number(steam.get("tst")) or None,
        activity=_activity(mode, grinding, process),
        process_phase=_text(process.get("l")),
        elapsed_seconds=_seconds(process.get("e")),
        shot_target_g=_number(fields.get("tw")),
        shot_progress_g=_number(process.get("pp")) if process.get("tt") == "volumetric" else None,
        scale_connected=connected,
        scale_source=source,
        weight_g=weight,
        scale_battery=battery if battery is not None and 0 <= battery <= 100 else None,
        tank_level=_number(fields.get("wl")),
        tank_distance_mm=_number(fields.get("tof")),
        tank_level_supported=_flag(fields.get("htl")),
        steam_level_supported=_flag(fields.get("hsl")),
        tank_low=None if tank_ok is None else not tank_ok,
        steam_boiler_low=_flag(fields.get("sbl")),
        system_state=system_state,
        system_message=_text(system.get("m")),
        error_code=error_code,
        controller_error=_controller_error(system_state, error_code),
        link_type=link,
        link_rssi=rssi,
        link_latency_ms=latency,
        link_retransmits=_integer(fields.get("rtx")),
        update_available=_flag(fields.get("up")),
        warnings=decode_warnings(fields.get("warn")),
    )
