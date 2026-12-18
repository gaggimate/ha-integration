"""Exercise push updates and history retention on loaded HA entries."""

from unittest.mock import AsyncMock, Mock, call, patch

from gaggimate_client import ShotRecord
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.gaggimate.const import DOMAIN
from homeassistant.components.gaggimate.services import GaggiMateService
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import FakeClient


async def test_warning_changes_and_duplicate_samples(
    hass: HomeAssistant, mock_client: FakeClient, mock_config_entry: MockConfigEntry
) -> None:
    """Do not republish duplicates or retain stale severity after clearing a warning."""
    entry = mock_config_entry
    entry.add_to_hass(hass)
    fields: dict[str, object] = {
        "warn": [{"k": "flush", "a": False, "l": 1}, {"k": "water", "a": True, "l": 2}]
    }
    mock_client.publish(93, True, fields=fields)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id(
        Platform.SENSOR, DOMAIN, f"{entry.entry_id}_warning_water"
    )
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "active"
    assert state.attributes["severity_level"] == 2

    listener = Mock()
    remove = entry.runtime_data.async_add_listener(listener)
    try:
        mock_client.publish(93, True, fields=fields)
        await hass.async_block_till_done()
        listener.assert_not_called()
        mock_client.publish(93, True, fields={"warn": [{"k": "water", "a": False}]})
        await hass.async_block_till_done()
        listener.assert_called_once_with()
    finally:
        remove()
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "inactive"
    assert "severity_level" not in state.attributes


async def test_trim_across_batch_boundary(
    hass: HomeAssistant, mock_client: FakeClient, mock_config_entry: MockConfigEntry
) -> None:
    """Resume after the tenth deletion and keep exactly the two newest shots."""
    mock_config_entry.add_to_hass(hass)
    mock_client.publish(93, True)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    history = [
        ShotRecord(i, i, duration_ms=1000, rating=0, flags=0) for i in range(13, 0, -1)
    ]
    with (
        patch.object(
            mock_client, "fetch_history", AsyncMock(return_value=history), create=True
        ),
        patch.object(
            mock_client, "delete_history_item", new_callable=AsyncMock, create=True
        ) as delete,
    ):
        await hass.services.async_call(
            DOMAIN,
            GaggiMateService.TRIM_SHOT_HISTORY,
            {"max_shots": 2, "keep_annotated": False},
            blocking=True,
        )
    assert delete.await_args_list == [call(i) for i in range(1, 12)]
