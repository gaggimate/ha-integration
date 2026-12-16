"""Firmware update commands and their preconditions."""

import asyncio
from contextlib import suppress
from typing import Literal

from ._state import Connection, firmware_updating, process_active
from ._transport import Transport
from ._update_state import OTA_WATCHDOG_GRACE
from .exceptions import GaggiMateConnectionError, GaggiMateDeviceError

_OTA_START_PENDING = 5.0


class FirmwareCommands(Transport):
    async def fetch_update_settings(self) -> None:
        """Request firmware settings, which arrive as a res:ota-settings event."""
        await self._command("req:ota-settings")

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
            if process_active(connection) or connection.fields.get("gact") != 0:
                raise GaggiMateDeviceError("GaggiMate is busy or its status is unknown")
            now = asyncio.get_running_loop().time()
            connection.update_pending_until = now + _OTA_START_PENDING
            connection.update_grace_until = now + OTA_WATCHDOG_GRACE
            try:
                await self._send(connection, {"tp": "req:ota-start", "cp": component})
            except BaseException:
                connection.update_pending_until = 0
                connection.update_grace_until = 0
                raise
            # The start has already been sent; a reboot may interrupt the settings request.
            with suppress(GaggiMateConnectionError):
                await self._send(connection, {"tp": "req:ota-settings"})

    async def check_for_updates(self, channel: Literal["latest", "nightly"] | None = None) -> None:
        """Check for updates, optionally switching to the requested channel."""
        connection = self._require_connection()
        async with connection.control_lock:
            self._require_update_idle(connection)
            selected = channel if channel is not None else connection.update_settings.get("channel")
            if selected not in ("latest", "nightly"):
                raise GaggiMateDeviceError("Unknown update channel")
            await self._send(
                connection, {"tp": "req:ota-settings", "update": True, "channel": selected}
            )

    async def set_update_channel(self, channel: Literal["latest", "nightly"]) -> None:
        """Select the firmware update channel and initiate a check."""
        await self.check_for_updates(channel)
