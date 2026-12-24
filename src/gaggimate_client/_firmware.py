"""Firmware update commands and their preconditions."""

import asyncio
from contextlib import suppress
from typing import Literal

from ._state import Connection, firmware_updating, process_active
from ._transport import Transport
from ._update_state import OTA_WATCHDOG_GRACE, reset_finished_update
from .exceptions import GaggiMateConnectionError, GaggiMateDeviceError
from .models import normalize_device_id

_OTA_SETTINGS_REQUEST = "req:ota-settings"
_OTA_START_PENDING = 5.0


class FirmwareCommands(Transport):
    async def fetch_update_settings(self) -> None:
        """Request firmware settings, which arrive as a res:ota-settings event."""
        await self._command(_OTA_SETTINGS_REQUEST)

    async def fetch_device_id(self) -> str | None:
        """Read installation identity on a fresh socket, tolerating legacy firmware."""
        connection = self._require_connection()
        previous = connection.update_settings
        await self.fetch_update_settings()
        try:
            async with asyncio.timeout(3):
                while connection.update_settings is previous:
                    if connection.failure is not None:
                        raise connection.failure
                    await connection.change.wait()
        except TimeoutError:
            return None
        settings = connection.update_settings
        device_id = normalize_device_id(settings.get("deviceId"))
        if "deviceId" in settings and device_id is None:
            raise GaggiMateDeviceError("Invalid GaggiMate installation ID")
        return device_id

    def _require_update_idle(self, connection: Connection) -> None:
        if firmware_updating(connection):
            raise GaggiMateDeviceError("A firmware update is already active")

    async def start_firmware_update(
        self, component: Literal["display", "controller", "both"]
    ) -> None:
        """Request installation; progress is provided by firmware events, not an ACK."""
        if component not in ("display", "controller", "both"):
            raise ValueError("Invalid firmware component")
        connection = self._require_connection()
        async with connection.control_lock:
            self._require_update_idle(connection)
            self._require_fresh_status(connection)
            grinder = connection.fields.get("gact")
            if type(grinder) is not int or grinder != 0 or process_active(connection):
                raise GaggiMateDeviceError("GaggiMate is busy or its status is unknown")
            now = asyncio.get_running_loop().time()
            previous = connection.update_pending_until, connection.update_grace_until
            previous_run = (
                connection.update_phase,
                connection.update_progress,
                connection.update_flashed,
            )
            reset_finished_update(connection)
            pending_until = now + _OTA_START_PENDING
            connection.update_pending_until = pending_until
            connection.update_grace_until = now + OTA_WATCHDOG_GRACE
            connection.notify_change()
            try:
                await self._send(connection, {"tp": "req:ota-start", "cp": component})
            except BaseException:
                # Progress received during the send supersedes our provisional state.
                if connection.update_pending_until == pending_until:
                    connection.update_pending_until = previous[0]
                    if connection.update_settings.get("updating") is not True:
                        connection.update_grace_until = previous[1]
                        (
                            connection.update_phase,
                            connection.update_progress,
                            connection.update_flashed,
                        ) = previous_run
                    connection.notify_change()
                raise
            # The start has already been sent; a reboot may interrupt the settings request.
            with suppress(GaggiMateConnectionError):
                await self._send(connection, {"tp": _OTA_SETTINGS_REQUEST})

    async def check_for_updates(self, channel: Literal["latest", "nightly"] | None = None) -> None:
        """Check for updates, optionally switching to the requested channel."""
        connection = self._require_connection()
        async with connection.control_lock:
            self._require_update_idle(connection)
            selected = channel if channel is not None else connection.update_settings.get("channel")
            if selected not in ("latest", "nightly"):
                raise GaggiMateDeviceError("Unknown update channel")
            await self._send(
                connection, {"tp": _OTA_SETTINGS_REQUEST, "update": True, "channel": selected}
            )

    async def set_update_channel(self, channel: Literal["latest", "nightly"]) -> None:
        """Select the firmware update channel and initiate a check."""
        await self.check_for_updates(channel)
