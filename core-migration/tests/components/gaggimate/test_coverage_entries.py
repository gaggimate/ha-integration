"""Guard registry ownership during migration and concurrent setup."""

from collections.abc import AsyncIterator
from unittest.mock import patch

from gaggimate_client import DeviceSnapshot
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.gaggimate.const import CONF_LEGACY_HOST, DOMAIN
from homeassistant.config_entries import (
    SOURCE_USER,
    SOURCE_ZEROCONF,
    ConfigEntryDisabler,
    ConfigEntryState,
)
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from .conftest import FakeClient
from .test_config_flow import discovery_info


@pytest.mark.parametrize(
    "data",
    [
        {},
        {CONF_HOST: "  "},
        {CONF_HOST: "coffee.local", CONF_PORT: True},
        {CONF_HOST: "coffee.local", CONF_PORT: 0},
        {CONF_HOST: "coffee.local", CONF_PORT: 65536},
        {CONF_HOST: "coffee.local", CONF_LEGACY_HOST: "another.local"},
    ],
)
async def test_invalid_legacy_data(
    hass: HomeAssistant, mock_client: FakeClient, data: dict[str, object]
) -> None:
    """Reject corrupt v1 entries before writing any defaults or connecting."""
    entry = MockConfigEntry(domain=DOMAIN, version=1, data=data)
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.MIGRATION_ERROR
    assert entry.version == 1
    assert entry.data == data
    assert mock_client.connections == 0


@pytest.mark.parametrize("platform", [DOMAIN, "other"])
async def test_unknown_registry_prefix(
    hass: HomeAssistant, mock_client: FakeClient, platform: str
) -> None:
    """Only a foreign prefix owned by GaggiMate should block migration."""
    entry = MockConfigEntry(domain=DOMAIN, version=1, data={CONF_HOST: "coffee.local"})
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    row = registry.async_get_or_create(
        Platform.SENSOR, platform, "unrelated_temperature", config_entry=entry
    )
    mock_client.publish(93, True)
    loaded = await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    if platform == DOMAIN:
        assert not loaded
        assert entry.state is ConfigEntryState.MIGRATION_ERROR
        assert entry.version == 1
        assert mock_client.connections == 0
    else:
        assert loaded
        assert entry.version == 2
        assert CONF_LEGACY_HOST not in entry.data
    saved = registry.async_get(row.entity_id)
    assert saved is not None
    assert saved.unique_id == row.unique_id


async def test_independent_legacy_machines(
    hass: HomeAssistant, mock_client: FakeClient
) -> None:
    """An unrelated pending migration must not block or inherit the first namespace."""
    kitchen = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        unique_id="kitchen.local",
        data={CONF_HOST: "kitchen.local"},
    )
    office = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        unique_id="office.local",
        disabled_by=ConfigEntryDisabler.USER,
        data={CONF_HOST: "office.local"},
    )
    kitchen.add_to_hass(hass)
    office.add_to_hass(hass)
    mock_client.publish(93, True)
    assert await hass.config_entries.async_setup(kitchen.entry_id)
    await hass.async_block_till_done()
    assert kitchen.data[CONF_LEGACY_HOST] == "kitchen.local"
    assert office.version == 1
    assert office.data == {CONF_HOST: "office.local"}
    assert (
        er.async_get(hass).async_get_entity_id(
            Platform.SENSOR, DOMAIN, "kitchen.local_current_temperature"
        )
        is not None
    )


async def test_discovery_loses_to_manual_entry(
    hass: HomeAssistant, mock_client: FakeClient, mock_config_entry: MockConfigEntry
) -> None:
    """A pending discovery must not add a second machine after manual setup."""
    flow = hass.config_entries.flow
    result = await flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovery_info()
    )
    assert result.get("step_id") == "discovery_confirm"
    mock_config_entry.add_to_hass(hass)
    result = await flow.async_configure(result["flow_id"], {})
    assert result.get("type") is FlowResultType.ABORT
    assert result.get("reason") == "already_configured"
    assert mock_client.connections == 0


async def test_duplicate_during_probe(
    hass: HomeAssistant, mock_client: FakeClient
) -> None:
    """Allow distinct endpoints but recheck ownership after receiving telemetry."""
    endpoint = {CONF_HOST: "coffee.local", CONF_PORT: 8080}
    for host, port in (("coffee.local", 80), ("other.local", 8080)):
        MockConfigEntry(
            domain=DOMAIN, data={CONF_HOST: host, CONF_PORT: port}
        ).add_to_hass(hass)
    winner = MockConfigEntry(domain=DOMAIN, data=endpoint)
    snapshots = mock_client.snapshots

    async def concurrent_setup() -> AsyncIterator[DeviceSnapshot]:
        winner.add_to_hass(hass)
        async for sample in snapshots():
            yield sample

    mock_client.publish(93, True)
    with patch.object(mock_client, "snapshots", concurrent_setup):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data=endpoint
        )
    assert result.get("type") is FlowResultType.ABORT
    assert result.get("reason") == "already_configured"
    assert mock_client.connections == 1
    assert not mock_client.open
    assert [
        e for e in hass.config_entries.async_entries(DOMAIN) if e.data == endpoint
    ] == [winner]
