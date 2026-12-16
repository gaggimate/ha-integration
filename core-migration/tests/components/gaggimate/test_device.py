"""Test registration of GaggiMate firmware metadata."""

from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.gaggimate.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .conftest import FakeClient


async def test_device_metadata_arrives_after_setup(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    """Update the existing device without waiting for metadata at setup."""
    mock_config_entry.add_to_hass(hass)
    mock_client.publish(93, True)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_client.metadata_requests == 1
    registry = dr.async_get(hass)
    identifier = (DOMAIN, mock_config_entry.entry_id)
    device = registry.async_get_device_by_identifier(
        identifier, mock_config_entry.entry_id
    )
    assert device is not None
    assert device.model is None
    assert device.sw_version is None

    mock_client.publish(
        93,
        True,
        {"hardware": "GaggiMate Pro Rev 1.0", "displayVersion": "v1.10.0"},
    )
    await hass.async_block_till_done()
    updated = registry.async_get_device_by_identifier(
        identifier, mock_config_entry.entry_id
    )
    assert updated is not None
    assert updated.id == device.id
    assert updated.model == "GaggiMate Pro Rev 1.0"
    assert updated.sw_version == "v1.10.0"

    mock_client.publish(93, True, {"displayVersion": "v1.11.0"})
    await hass.async_block_till_done()
    updated = registry.async_get_device_by_identifier(
        identifier, mock_config_entry.entry_id
    )
    assert updated is not None
    assert updated.id == device.id
    assert updated.model == "GaggiMate Pro Rev 1.0"
    assert updated.sw_version == "v1.11.0"
