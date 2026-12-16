"""Public GaggiMate client API."""

import asyncio

from ._controls import MachineControls
from ._diagnostics import Diagnostics
from ._firmware import FirmwareCommands
from ._shot_commands import ShotCommands


class GaggiMateClient(MachineControls, FirmwareCommands, ShotCommands, Diagnostics):
    """Communicate with GaggiMate using a caller-owned aiohttp session."""

    async def prime_metadata(self) -> None:
        """Request initial profile and firmware metadata without changing the device."""
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self.fetch_update_settings())
            tasks.create_task(self.list_profiles())
