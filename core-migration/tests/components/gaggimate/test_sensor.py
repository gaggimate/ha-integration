"""Test GaggiMate push sensors and entry lifecycle."""

import asyncio

from gaggimate_client import GaggiMateConnectionError
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.gaggimate.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .conftest import DEVICE_ID, FakeClient

_TEMPERATURE = "sensor.gaggimate_temperature"
_PRESSURE = "sensor.gaggimate_pressure"


def _get_state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, f"No state for {entity_id}"
    return state.state


@pytest.mark.parametrize(
    "disconnect", [GaggiMateConnectionError("offline"), None], ids=["error", "end"]
)
async def test_push_reconnect_and_unload(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_client: FakeClient,
    disconnect: Exception | None,
) -> None:
    """Publish push updates, recover from disconnect, then close on unload."""
    mock_config_entry.add_to_hass(hass)
    mock_client.publish(93, True)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert _get_state(hass, _TEMPERATURE) == "93"
    pressure = er.async_get(hass).async_get(_PRESSURE)
    assert pressure is not None
    assert pressure.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(_PRESSURE) is None

    mock_client.publish(94, True)
    await hass.async_block_till_done()
    assert _get_state(hass, _TEMPERATURE) == "94"

    mock_client.updates.put_nowait(disconnect)
    await hass.async_block_till_done()
    async with asyncio.timeout(5):
        while _get_state(hass, _TEMPERATURE) != STATE_UNAVAILABLE:
            await asyncio.sleep(0.01)
    assert not mock_client.open

    mock_client.publish(94, True)
    async with asyncio.timeout(5):
        while _get_state(hass, _TEMPERATURE) == STATE_UNAVAILABLE:
            await asyncio.sleep(0.01)
    assert mock_client.connections == 2
    assert _get_state(hass, _TEMPERATURE) == "94"

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert not mock_client.open
    assert _get_state(hass, _TEMPERATURE) == STATE_UNAVAILABLE


async def test_latest_software_version_before_and_after_check(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    """Expose an unknown version until the machine reports its check result."""
    mock_config_entry.add_to_hass(hass)
    mock_client.publish(93, True, {"displayVersion": "v1.10.0", "latestVersion": ""})
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id(
        Platform.SENSOR, DOMAIN, f"{mock_config_entry.entry_id}_latest_software_version"
    )
    assert entity_id is not None
    assert _get_state(hass, entity_id) == STATE_UNKNOWN

    mock_client.publish(93, True, {"latestVersion": "1.10.0"})
    await hass.async_block_till_done()
    assert _get_state(hass, entity_id) == "1.10.0"


async def test_add_pressure_only_when_supported(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    """Wait for a capability flag before exposing an enabled pressure sensor."""
    mock_config_entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        Platform.SENSOR,
        DOMAIN,
        f"{mock_config_entry.entry_id}_pressure_bar",
        config_entry=mock_config_entry,
        suggested_object_id="gaggimate_pressure",
    )
    mock_client.publish(93, False)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert _get_state(hass, _TEMPERATURE) == "93"
    assert hass.states.get(_PRESSURE) is None

    mock_client.publish(93, True)
    await hass.async_block_till_done()
    assert _get_state(hass, _PRESSURE) == "0"


async def test_setup_retry(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    """Let Home Assistant retry when no telemetry can be read during setup."""
    mock_config_entry.add_to_hass(hass)
    mock_client.updates.put_nowait(GaggiMateConnectionError("offline"))
    assert not await hass.config_entries.async_setup(mock_config_entry.entry_id)
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    assert not mock_client.open


async def test_unexpected_setup_error(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    """Surface an unexpected startup exception instead of leaving setup waiting."""
    mock_config_entry.add_to_hass(hass)
    mock_client.updates.put_nowait(RuntimeError("unexpected"))
    assert not await hass.config_entries.async_setup(mock_config_entry.entry_id)
    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    assert not mock_client.open


async def test_reconnect_wrong_installation(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    """Keep the old machine unavailable and block commands while checking a new socket."""
    entry = mock_config_entry
    entry.add_to_hass(hass)
    mock_client.device_id = DEVICE_ID
    mock_client.publish(93, True)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    mock_client.device_id = "54a45661-0cd8-4cef-8cca-434fbf1f0b0a"
    mock_client.updates.put_nowait(None)
    async with asyncio.timeout(5):
        while mock_client.connections < 2:
            await asyncio.sleep(0.01)
        with pytest.raises(HomeAssistantError):
            await entry.runtime_data.client.list_profiles()
        mock_client.publish(99, True)
        while mock_client.open:
            await asyncio.sleep(0.01)
    assert entry.unique_id == DEVICE_ID
    assert _get_state(hass, _TEMPERATURE) == STATE_UNAVAILABLE
    assert await hass.config_entries.async_unload(entry.entry_id)
