"""Test the GaggiMate diagnostics download."""

from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator
from syrupy.assertion import SnapshotAssertion

from homeassistant.core import HomeAssistant

from .conftest import FakeClient


async def test_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_config_entry: MockConfigEntry,
    mock_client: FakeClient,
    snapshot: SnapshotAssertion,
) -> None:
    """Expose selected metadata without leaking the raw settings response."""
    mock_client.publish(
        93,
        True,
        {
            "displayVersion": "v1.10.0",
            "controllerVersion": "v1.9.9",
            "unexpected_field": "not for diagnostics",
        },
    )
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert (
        await get_diagnostics_for_config_entry(hass, hass_client, mock_config_entry)
        == snapshot
    )
