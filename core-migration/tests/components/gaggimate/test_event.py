"""Test GaggiMate event routing and payload filtering through Home Assistant."""

from gaggimate_client import MachineEvent
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.gaggimate.const import DOMAIN
from homeassistant.const import STATE_UNKNOWN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import FakeClient


@pytest.fixture
async def events(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_client: FakeClient
) -> dict[str, str]:
    """Set up both event groups and resolve their registered IDs."""
    mock_config_entry.add_to_hass(hass)
    mock_client.publish(93, True)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    result = {}
    for group in ("shot", "machine"):
        entity_id = er.async_get(hass).async_get_entity_id(
            Platform.EVENT, DOMAIN, f"{mock_config_entry.entry_id}_{group}_events"
        )
        assert entity_id is not None
        assert hass.states.is_state(entity_id, STATE_UNKNOWN)
        result[group] = entity_id
    return result


@pytest.mark.parametrize(
    ("group", "kind", "payload", "event_type", "attributes"),
    [
        ("shot", "evt:history-shot-saved", {"id": 0}, "shot_saved", {"shot_id": 0}),
        (
            "shot",
            "evt:history-shot-saved",
            {"id": True},
            "shot_saved",
            {"shot_id": None},
        ),
        (
            "shot",
            "evt:shot-finished-stats",
            {"maxPressure": 9, "avgFlow": 1.25},
            "shot_finished",
            {"max_pressure_bar": 9.0, "avg_flow_ml_s": 1.25},
        ),
        (
            "shot",
            "evt:shot-finished-stats",
            {"maxPressure": float("inf"), "avgFlow": float("nan")},
            "shot_finished",
            {"max_pressure_bar": None, "avg_flow_ml_s": None},
        ),
        (
            "shot",
            "evt:shot-finished-stats",
            {"maxPressure": 10**400, "avgFlow": "1.5"},
            "shot_finished",
            {"max_pressure_bar": None, "avg_flow_ml_s": None},
        ),
        (
            "machine",
            "evt:scale:disconnect",
            {"name": "Scale", "address": "test-address"},
            "scale_disconnected",
            {"name": "Scale", "address": "test-address"},
        ),
        (
            "machine",
            "evt:scale:disconnect",
            {"name": 42},
            "scale_disconnected",
            {"name": None, "address": None},
        ),
        (
            "machine",
            "evt:autotune-result",
            {"pid": "steam"},
            "autotune_result",
            {"pid": "steam"},
        ),
        ("machine", "evt:autotune-failed", {}, "autotune_failed", {}),
    ],
    ids=[
        "saved",
        "boolean-id",
        "stats",
        "nonfinite",
        "overflow",
        "scale",
        "malformed-scale",
        "pid",
        "failed",
    ],
)
async def test_event_attributes(
    hass: HomeAssistant,
    events: dict[str, str],
    mock_client: FakeClient,
    group: str,
    kind: str,
    payload: dict[str, object],
    event_type: str,
    attributes: dict[str, object],
) -> None:
    """Publish only allowlisted fields and never update the unrelated group."""
    mock_client.events.put_nowait(MachineEvent(kind, {**payload, "extra": "private"}))
    await hass.async_block_till_done()
    state = hass.states.get(events[group])
    assert state is not None
    assert state.state != STATE_UNKNOWN
    assert state.attributes["event_type"] == event_type
    assert event_type in state.attributes["event_types"]
    assert "extra" not in state.attributes
    for key, value in attributes.items():
        assert state.attributes[key] == value
        assert type(state.attributes[key]) is type(value)
    other = "machine" if group == "shot" else "shot"
    assert hass.states.is_state(events[other], STATE_UNKNOWN)


async def test_unknown_and_successive_events(
    hass: HomeAssistant, events: dict[str, str], mock_client: FakeClient
) -> None:
    """Ignore unrelated messages and replace attributes on a different shot event."""
    entity_id = events["shot"]
    mock_client.events.put_nowait(MachineEvent("evt:history-shot-saved", {"id": 17}))
    await hass.async_block_till_done()
    saved = hass.states.get(entity_id)
    assert saved is not None
    assert saved.attributes["shot_id"] == 17
    mock_client.events.put_nowait(MachineEvent("evt:unrecognized", {"id": 18}))
    await hass.async_block_till_done()
    assert hass.states.get(entity_id) is saved
    assert hass.states.is_state(events["machine"], STATE_UNKNOWN)
    mock_client.events.put_nowait(
        MachineEvent("evt:shot-finished-stats", {"avgFlow": 0})
    )
    await hass.async_block_till_done()
    finished = hass.states.get(entity_id)
    assert finished is not None
    assert finished.attributes["event_type"] == "shot_finished"
    assert finished.attributes["avg_flow_ml_s"] == 0
    assert "shot_id" not in finished.attributes
