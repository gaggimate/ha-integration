"""Decode the private GaggiMate wire format."""

import json
from collections import Counter
from enum import Enum
from math import isfinite
from typing import cast

from .exceptions import GaggiMateDeviceError
from .models import HardwareScaleStatus, MachineStatus, ProfileSummary


class _Field(Enum):
    INVALID_OR_MISSING = 0


def _measurement(value: object, /) -> float | _Field | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _Field.INVALID_OR_MISSING
    try:
        number = float(value)
    except OverflowError:
        return _Field.INVALID_OR_MISSING
    return number if isfinite(number) else _Field.INVALID_OR_MISSING


def decode_status(message: str, previous: MachineStatus, /) -> MachineStatus | None:
    """Merge a telemetry update, or return None for irrelevant or invalid frames."""
    payload = decode_message(message)
    if payload is None or payload.get("tp") != "evt:status":
        return None
    return merge_measurements(payload, previous)


def merge_measurements(
    payload: dict[str, object], previous: MachineStatus, /
) -> MachineStatus | None:
    """Apply supported measurements from a decoded status frame."""
    temperature = _measurement(payload.get("ct", _Field.INVALID_OR_MISSING))
    pressure = _measurement(payload.get("pr", _Field.INVALID_OR_MISSING))
    if temperature is _Field.INVALID_OR_MISSING and pressure is _Field.INVALID_OR_MISSING:
        return None

    # Invalid or omitted fields leave the previous value alone; explicit null clears it.
    return MachineStatus(
        temperature_c=temperature
        if isinstance(temperature, float) or temperature is None
        else previous.temperature_c,
        pressure_bar=pressure
        if isinstance(pressure, float) or pressure is None
        else previous.pressure_bar,
    )


def decode_message(message: str) -> dict[str, object] | None:
    """Decode a firmware message, ignoring non-object JSON."""
    try:
        decoded: object = json.loads(message)
    except ValueError, RecursionError:
        return None
    if not isinstance(decoded, dict):
        return None
    return cast(dict[str, object], decoded)


def parse_profiles(value: object) -> dict[str, str]:
    """Keep every selectable profile, reserving literal labels before adding IDs."""
    profiles = parse_profile_summaries(value)
    counts = Counter(profile.label for profile in profiles)
    options: dict[str, str] = {}
    for profile in profiles:
        label = profile.label
        if counts[label] > 1:
            label = f"{label} ({profile.id})"
            while label in counts or label in options:
                label += "*"
        options[label] = profile.id
    return options


def parse_profile_summaries(value: object) -> list[ProfileSummary]:
    """Retain profile identity and utility flags, even for duplicate labels."""
    if not isinstance(value, list):
        raise GaggiMateDeviceError("Invalid profile list")
    profiles: list[ProfileSummary] = []
    for item in cast(list[object], value):
        if isinstance(item, dict):
            profile = cast(dict[str, object], item)
            label, identifier = profile.get("label"), profile.get("id")
            if isinstance(label, str) and isinstance(identifier, str) and label and identifier:
                utility = profile.get("utility")
                profiles.append(
                    ProfileSummary(
                        identifier, label, utility if isinstance(utility, bool) else None
                    )
                )
    return profiles


def parse_notes(value: object) -> dict[str, object]:
    """Parse a possibly empty shot annotations object."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise GaggiMateDeviceError("Invalid shot notes")
    return cast(dict[str, object], value)


def parse_warnings(value: object) -> tuple[dict[str, object], ...]:
    """Return the warning records in a firmware confirmation event."""
    if not isinstance(value, list):
        return ()
    return tuple(
        cast(dict[str, object], item)
        for item in cast(list[object], value)
        if isinstance(item, dict)
    )


def decode_profile(value: object) -> dict[str, object]:
    """Return a complete profile object or reject an invalid response."""
    if not isinstance(value, dict):
        raise GaggiMateDeviceError("Invalid brew profile")
    return cast(dict[str, object], value)


def decode_hardware_scale(payload: dict[str, object]) -> HardwareScaleStatus:
    """Decode the latest load-cell diagnostic message."""
    first, second = payload.get("c1v"), payload.get("c2v")
    first_valid = first if isinstance(first, bool) else None
    second_valid = second if isinstance(second, bool) else None
    return HardwareScaleStatus(
        _weight(payload.get("c1"), first_valid),
        _weight(payload.get("c2"), second_valid),
        first_valid,
        second_valid,
    )


def _weight(value: object, valid: bool | None) -> float | None:
    if valid is not True or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        reading = float(value)
    except OverflowError:
        return None
    return reading if isfinite(reading) else None
