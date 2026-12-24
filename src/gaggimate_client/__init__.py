"""Asynchronous GaggiMate client."""

from ._machine_details import MachineDetails, MachineWarning
from .client import GaggiMateClient
from .exceptions import (
    GaggiMateConnectionError,
    GaggiMateDeviceError,
    GaggiMateError,
    GaggiMateTimeoutError,
)
from .models import (
    DeviceSnapshot,
    FirmwareStatus,
    HardwareScaleStatus,
    MachineEvent,
    MachineStatus,
    ProfileSummary,
    ScaleInfo,
    ShotRecord,
    normalize_device_id,
)

__all__ = [
    "DeviceSnapshot",
    "FirmwareStatus",
    "GaggiMateClient",
    "GaggiMateConnectionError",
    "GaggiMateDeviceError",
    "GaggiMateError",
    "GaggiMateTimeoutError",
    "HardwareScaleStatus",
    "MachineDetails",
    "MachineEvent",
    "MachineStatus",
    "MachineWarning",
    "ProfileSummary",
    "ScaleInfo",
    "ShotRecord",
    "normalize_device_id",
]
