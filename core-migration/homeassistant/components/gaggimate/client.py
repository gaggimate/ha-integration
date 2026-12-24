"""Create and validate a GaggiMate connection using Home Assistant's session."""

import asyncio
from collections.abc import AsyncIterator

from gaggimate_client import (
    DeviceSnapshot,
    GaggiMateClient,
    GaggiMateConnectionError,
    GaggiMateTimeoutError,
)

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import FIRST_SAMPLE_TIMEOUT


def create_client(hass: HomeAssistant, host: str, port: int) -> GaggiMateClient:
    """Create a client without connecting or taking ownership of the session."""
    return GaggiMateClient(host, port=port, session=async_get_clientsession(hass))


async def async_probe(
    client: GaggiMateClient,
    snapshots: AsyncIterator[DeviceSnapshot],
) -> tuple[DeviceSnapshot, str | None]:
    """Wait for a usable reading and distinguish it from a WebSocket handshake."""
    device_id = await client.fetch_device_id()
    try:
        async with asyncio.timeout(FIRST_SAMPLE_TIMEOUT):
            async for snapshot in snapshots:
                if snapshot.measurements.temperature_c is not None:
                    # A late settings response can arrive while waiting for telemetry.
                    reported = snapshot.firmware.device_id
                    if reported and device_id and reported != device_id:
                        raise GaggiMateConnectionError(
                            "Inconsistent GaggiMate installation ID"
                        )
                    return snapshot, reported or device_id
    except TimeoutError as err:
        raise GaggiMateTimeoutError(
            "Timed out waiting for a temperature reading"
        ) from err
    raise GaggiMateTimeoutError(
        "GaggiMate closed the stream before reporting temperature"
    )
