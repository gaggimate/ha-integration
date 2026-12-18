"""Track firmware progress and expected connection silence."""

import asyncio

from ._state import Connection

OTA_WATCHDOG_GRACE = 180.0


def apply_update_settings(connection: Connection, payload: dict[str, object]) -> None:
    """Apply a complete settings response, including updates started outside this client."""
    connection.update_settings = payload.copy()
    now = asyncio.get_running_loop().time()
    if payload.get("updating") is True:
        if connection.update_phase not in (1, 2, 3):
            reset_finished_update(connection)
        connection.update_grace_until = now + OTA_WATCHDOG_GRACE
    elif connection.update_phase is None and now >= connection.update_pending_until:
        connection.update_grace_until = 0


def apply_update_progress(connection: Connection, payload: dict[str, object]) -> bool:
    """Apply valid progress and return whether the caller should refresh settings."""
    phase = payload.get("phase")
    if type(phase) is not int or not 0 <= phase <= 5:
        return False

    now = asyncio.get_running_loop().time()
    connection.update_phase = phase
    connection.update_pending_until = 0
    if phase in (1, 2, 3):
        progress = payload.get("progress")
        connection.update_progress = min(max(progress, 0), 100) if type(progress) is int else 0
        connection.update_flashed = True
        connection.update_grace_until = now + OTA_WATCHDOG_GRACE
        return False

    connection.update_progress = 100 if phase == 4 else None
    if phase != 4:
        connection.update_flashed = False
    connection.update_grace_until = 0
    connection.update_status_baseline = now
    connection.update_settings["updating"] = False
    return True


def reset_finished_update(connection: Connection) -> None:
    """Forget the previous update when the display resumes normal operation."""
    connection.update_phase = None
    connection.update_progress = None
    connection.update_flashed = False
    connection.update_grace_until = 0
