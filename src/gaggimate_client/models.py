"""Public GaggiMate models."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from ._machine_details import (
    MachineDetails,
    MachineWarning,
    decode_machine_details,
    decode_warnings,
)


@dataclass(frozen=True, slots=True)
class MachineStatus:
    """Current measurements in the units reported by the firmware."""

    temperature_c: float | None = None
    pressure_bar: float | None = None


@dataclass(frozen=True, slots=True)
class MachineEvent:
    """An event or unsolicited response published by the device."""

    kind: str
    payload: dict[str, object]


@dataclass(frozen=True, slots=True)
class ProfileSummary:
    """An entry in the compact profile list; utility is None if not reported."""

    id: str
    label: str
    utility: bool | None = None


@dataclass(frozen=True, slots=True)
class ShotRecord:
    """An indexed shot; duration is in milliseconds."""

    id: int | str
    timestamp: int
    duration_ms: int
    rating: int
    flags: int
    final_weight_g: float | None = None
    profile_id: str | None = None
    profile_name: str | None = None
    average_temperature_c: float | None = None
    max_pressure_bar: float | None = None
    average_flow_ml_s: float | None = None


@dataclass(frozen=True, slots=True)
class DeviceSnapshot:
    """Merged telemetry and device state, detached from the active connection."""

    measurements: MachineStatus
    fields: dict[str, object]
    profiles: dict[str, str]
    brew_confirmation: tuple[dict[str, object], ...] | None
    firmware: FirmwareStatus
    hardware_scale: HardwareScaleStatus | None = None

    @property
    def details(self) -> MachineDetails:
        """Return the normalized operating state and auxiliary measurements."""
        return decode_machine_details(self.fields)

    @property
    def pending_brew_warnings(self) -> tuple[MachineWarning, ...]:
        """Return decoded warnings blocking the current brew start."""
        return decode_warnings(self.brew_confirmation)

    @property
    def pressure_supported(self) -> bool | None:
        """Return whether the firmware reports a pressure sensor."""
        value = self.fields.get("cp")
        return value if isinstance(value, bool) else None

    @property
    def sd_card_present(self) -> bool | None:
        """Return whether the firmware reports an SD card."""
        value = self.fields.get("sd")
        return value if isinstance(value, bool) else None

    @property
    def headless(self) -> bool | None:
        """Return whether the firmware runs without a display."""
        value = self.fields.get("hl")
        return value if isinstance(value, bool) else None


def normalize_device_id(value: object) -> str | None:
    """Accept only canonical, hyphenated display installation UUIDs (v4)."""
    if not isinstance(value, str) or len(value) != 36:
        return None
    try:
        parsed = UUID(value)
    except ValueError:
        return None
    return str(parsed) if parsed.version == 4 and str(parsed) == value.lower() else None


@dataclass(frozen=True, slots=True)
class FirmwareStatus:
    """Last reported firmware settings and update progress."""

    settings: dict[str, object]
    phase: int | None
    progress: int | None
    updating: bool
    flashed: bool = False

    @property
    def device_id(self) -> str | None:
        """Return the display installation ID, if reported by the firmware."""
        return normalize_device_id(self.settings.get("deviceId"))

    @property
    def hardware_model(self) -> str | None:
        """Return the model reported by the GaggiMate firmware."""
        return self._text_setting("hardware")

    @property
    def display_version(self) -> str | None:
        """Return the installed display firmware version."""
        return self._text_setting("displayVersion")

    @property
    def controller_version(self) -> str | None:
        """Return the installed controller firmware version."""
        return self._text_setting("controllerVersion")

    @property
    def latest_version(self) -> str | None:
        """Return the version offered by the configured channel."""
        return self._text_setting("latestVersion")

    @property
    def update_channel(self) -> Literal["latest", "nightly"] | None:
        """Return the supported update channel reported by the firmware."""
        value = self.settings.get("channel")
        if value == "latest":
            return "latest"
        if value == "nightly":
            return "nightly"
        return None

    @property
    def display_update_available(self) -> bool | None:
        """Return whether the firmware offers a display update."""
        value = self.settings.get("displayUpdateAvailable")
        return value if isinstance(value, bool) else None

    @property
    def controller_update_available(self) -> bool | None:
        """Return whether the firmware offers a controller update."""
        value = self.settings.get("controllerUpdateAvailable")
        return value if isinstance(value, bool) else None

    def _text_setting(self, key: str) -> str | None:
        value = self.settings.get(key)
        return (value.strip() or None) if isinstance(value, str) else None


@dataclass(frozen=True, slots=True)
class ScaleInfo:
    """Read-only Bluetooth scale diagnostics; absent values are unknown."""

    connected: bool | None
    name: str | None
    rssi_dbm: int | None
    battery_percent: int | None


@dataclass(frozen=True, slots=True)
class HardwareScaleStatus:
    """Latest readings and validity flags for the two hardware load cells."""

    cell_1_g: float | None
    cell_2_g: float | None
    cell_1_valid: bool | None
    cell_2_valid: bool | None
