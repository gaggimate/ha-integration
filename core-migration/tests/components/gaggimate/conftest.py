"""Fixtures for GaggiMate tests."""

import asyncio
from collections.abc import AsyncGenerator, Generator
from typing import Self
from unittest.mock import patch

from gaggimate_client import DeviceSnapshot, FirmwareStatus, MachineEvent, MachineStatus
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.gaggimate.const import DOMAIN
from homeassistant.const import CONF_HOST, CONF_PORT

DEVICE_ID = "2e5b7c58-65eb-4380-b639-dcd2dfd80f71"


class FakeClient:
    """Simulate the public client contract without speaking the device protocol."""

    def __init__(self) -> None:
        """Initialize an empty telemetry queue."""
        self.updates: asyncio.Queue[DeviceSnapshot | Exception | None] = asyncio.Queue()
        self.events: asyncio.Queue[MachineEvent] = asyncio.Queue()
        self.connections = 0
        self.open = False
        self.metadata_requests = 0
        self.device_id: str | None = None

    @property
    def connected(self) -> bool:
        """Return whether the simulated socket is open."""
        return self.open

    @property
    def connection_generation(self) -> int:
        """Identify the current simulated connection."""
        return self.connections

    async def fetch_device_id(self) -> str | None:
        """Report the installation ID for this connection."""
        return self.device_id

    async def fetch_update_settings(self) -> None:
        """Record firmware metadata requests independently of identity."""
        self.metadata_requests += 1

    async def list_profiles(self) -> dict[str, str]:
        """Return the fake profile list."""
        return {}

    async def next_event(self) -> MachineEvent:
        """Wait for the next fake machine event."""
        return await self.events.get()

    def publish(
        self,
        temperature: float | None,
        pressure_supported: bool,
        settings: dict[str, object] | None = None,
        *,
        fields: dict[str, object] | None = None,
    ) -> None:
        """Queue a device snapshot with a valid zero pressure reading."""
        self.updates.put_nowait(
            DeviceSnapshot(
                MachineStatus(temperature, 0),
                {"cp": pressure_supported, **(fields or {})},
                {},
                None,
                FirmwareStatus(settings or {}, None, None, False),
            )
        )

    async def __aenter__(self) -> Self:
        """Open a fake connection."""
        self.connections += 1
        self.open = True
        return self

    async def __aexit__(self, *_: object) -> None:
        """Close the fake connection."""
        self.open = False

    async def snapshots(self) -> AsyncGenerator[DeviceSnapshot]:
        """Yield the next snapshot, or raise a connection failure."""
        while True:
            item = await self.updates.get()
            if item is None:
                return
            if isinstance(item, Exception):
                raise item
            yield item


@pytest.fixture
def mock_client() -> Generator[FakeClient]:
    """Mock the package constructor while leaving the HA adapter intact."""
    client = FakeClient()
    with patch(
        "homeassistant.components.gaggimate.client.GaggiMateClient", return_value=client
    ):
        yield client


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Create a local GaggiMate entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="gaggimate.local",
        data={CONF_HOST: "gaggimate.local", CONF_PORT: 80},
    )
