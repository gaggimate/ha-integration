"""Public GaggiMate client API."""

import asyncio

from ._controls import MachineControls
from ._diagnostics import Diagnostics
from ._firmware import FirmwareCommands
from ._shot_commands import ShotCommands
from .exceptions import GaggiMateDeviceError
from .models import normalize_device_id


class GaggiMateClient(MachineControls, FirmwareCommands, ShotCommands, Diagnostics):
    """Communicate with GaggiMate using a caller-owned aiohttp session."""

    async def fetch_device_id(self) -> str | None:
        """Query display identity, allowing silence from older firmware."""
        try:
            async with asyncio.timeout(3):
                response = await self._request("req:identity")
        except TimeoutError:
            # A failed write is not evidence of an unsupported request.
            self._require_connection()
            return None
        if not (device_id := normalize_device_id(response.get("deviceId"))):
            raise GaggiMateDeviceError("Invalid GaggiMate installation ID")
        return device_id

    async def prime_metadata(self) -> None:
        """Request initial profile and firmware metadata without changing the device."""
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.fetch_update_settings())
            tasks.create_task(self.list_profiles())
