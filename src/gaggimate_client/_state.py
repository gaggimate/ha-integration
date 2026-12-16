"""Per-connection state, machine status and snapshot projections."""

import asyncio
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field

from aiohttp import ClientWebSocketResponse

from ._protocol import parse_notes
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
    pending: dict[str, asyncio.Future[dict[str, object]]] = field(default_factory=lambda: {})
    reader: asyncio.Task[None] | None = None
    failure: GaggiMateConnectionError | None = None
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


def is_active_process(value: object) -> bool:
    return _process_state(value).get("a") == 1


def _process_state(value: object) -> dict[str, object]:
    try:
        return parse_notes(value)
    except GaggiMateDeviceError:
        return {}


def process_active(connection: Connection) -> bool:
    return _process_state(connection.fields.get("process")).get("a") == 1


def other_process_active(connection: Connection) -> bool:
    process = _process_state(connection.fields.get("process"))
    return process.get("a") == 1 and process.get("s") != "grind"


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
