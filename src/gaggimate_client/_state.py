"""Per-connection state, machine status and snapshot projections."""

import asyncio
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field
from typing import cast

from aiohttp import ClientWebSocketResponse

from .exceptions import GaggiMateConnectionError, GaggiMateDeviceError
from .models import DeviceSnapshot, FirmwareStatus, HardwareScaleStatus, MachineEvent, MachineStatus


@dataclass(slots=True)
class Connection:
    websocket: ClientWebSocketResponse
    status: MachineStatus = field(default_factory=MachineStatus)
    ready: bool = False
    last_status_at: float | None = None
    reading: bool = False
    updates: deque[MachineStatus] = field(default_factory=lambda: deque(maxlen=64))
    change: asyncio.Event = field(default_factory=asyncio.Event)
    fields: dict[str, object] = field(default_factory=lambda: {})
    events: asyncio.Queue[MachineEvent] = field(default_factory=lambda: asyncio.Queue(64))
    pending: dict[str, tuple[str, asyncio.Future[dict[str, object]]]] = field(
        default_factory=lambda: {}
    )
    reader: asyncio.Task[None] | None = None
    failure: GaggiMateConnectionError | None = None
    temperature_pending: tuple[float, float] | None = None
    steam_pending: tuple[bool, float] | None = None
    update_pending_until: float = 0
    update_settings: dict[str, object] = field(default_factory=lambda: {})
    update_phase: int | None = None
    update_progress: int | None = None
    update_flashed: bool = False
    update_status_baseline: float = 0
    update_grace_until: float = 0
    update_refresh: asyncio.Task[None] | None = None
    profiles: dict[str, str] = field(default_factory=lambda: {})
    brew_confirmation: tuple[dict[str, object], ...] | None = None
    revision: int = 0
    hardware_scale: HardwareScaleStatus | None = None
    control_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def notify_change(self) -> None:
        self.revision += 1
        self.change.set()
        self.change = asyncio.Event()


def is_active_process(value: object) -> bool:
    return isinstance(value, dict) and cast(dict[str, object], value).get("a") == 1


def process_active(connection: Connection, *, exclude_grind: bool = False) -> bool:
    value = connection.fields.get("process")
    if value is None:
        return False
    if not isinstance(value, dict):
        raise GaggiMateDeviceError("Process state is unknown")
    process = cast(dict[str, object], value)
    active = process.get("a")
    if type(active) is not int or active not in (0, 1):
        raise GaggiMateDeviceError("Process state is unknown")
    return active == 1 and not (exclude_grind and process.get("s") == "grind")


def firmware_updating(connection: Connection) -> bool:
    now = asyncio.get_running_loop().time()
    return (
        now < connection.update_pending_until
        or connection.update_settings.get("updating") is True
        or connection.update_phase in (1, 2, 3)
        or (connection.update_phase == 4 and connection.update_flashed)
    )


def snapshot(connection: Connection) -> DeviceSnapshot:
    return DeviceSnapshot(
        connection.status,
        deepcopy(connection.fields),
        connection.profiles.copy(),
        deepcopy(connection.brew_confirmation),
        FirmwareStatus(
            deepcopy(connection.update_settings),
            connection.update_phase,
            connection.update_progress,
            firmware_updating(connection),
            connection.update_flashed,
        ),
        connection.hardware_scale,
    )
