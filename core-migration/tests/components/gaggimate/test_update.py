"""Test GaggiMate firmware entities through Home Assistant."""

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

from gaggimate_client import (
    DeviceSnapshot,
    FirmwareStatus,
    GaggiMateDeviceError,
    MachineStatus,
)
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.gaggimate.const import DOMAIN
from homeassistant.components.update import UpdateEntityFeature
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .conftest import FakeClient

_KEYS = ("display_firmware_update", "controller_firmware_update", "firmware_update")
_SETTINGS: dict[str, object] = {
    "channel": "latest",
    "displayVersion": "v2",
    "controllerVersion": "v2",
    "latestVersion": "nightly-1",
    "displayUpdateAvailable": True,
    "controllerUpdateAvailable": True,
}


def _states(hass: HomeAssistant, entry: MockConfigEntry) -> list[State]:
    """Return display, controller and combined states in that order."""
    states = []
    for key in _KEYS:
        entity_id = er.async_get(hass).async_get_entity_id(
            Platform.UPDATE, DOMAIN, f"{entry.entry_id}_{key}"
        )
        assert entity_id is not None
        state = hass.states.get(entity_id)
        assert state is not None
        states.append(state)
    return states


@pytest.fixture
def start(mock_client: FakeClient) -> Generator[AsyncMock]:
    """Record firmware requests on the telemetry fake."""
    with patch.object(
        mock_client, "start_firmware_update", new_callable=AsyncMock, create=True
    ) as command:
        yield command


@pytest.fixture
async def setup_machine(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_client: FakeClient
) -> MockConfigEntry:
    """Start without any indication of OTA support."""
    entry = mock_config_entry
    entry.add_to_hass(hass)
    mock_client.publish(93, True)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.states.async_entity_ids(Platform.UPDATE)
    return entry


async def test_channel_controls(
    hass: HomeAssistant, setup_machine: MockConfigEntry, mock_client: FakeClient
) -> None:
    """Follow the broadcast channel and lock both controls during OTA."""
    mock_client.publish(93, True, _SETTINGS)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    channel = registry.async_get_entity_id(
        Platform.SELECT, DOMAIN, f"{setup_machine.entry_id}_update_channel"
    )
    check = registry.async_get_entity_id(
        Platform.BUTTON, DOMAIN, f"{setup_machine.entry_id}_check_for_updates"
    )
    assert channel
    assert check
    with (
        patch.object(
            mock_client, "set_update_channel", new_callable=AsyncMock, create=True
        ) as select,
        patch.object(
            mock_client, "check_for_updates", new_callable=AsyncMock, create=True
        ) as refresh,
    ):
        await hass.services.async_call(
            Platform.BUTTON, "press", {ATTR_ENTITY_ID: check}, blocking=True
        )
        refresh.assert_awaited_once_with()
        await hass.services.async_call(
            Platform.SELECT,
            "select_option",
            {ATTR_ENTITY_ID: channel, "option": "nightly"},
            blocking=True,
        )
        select.assert_awaited_once_with("nightly")
    assert hass.states.is_state(channel, "latest")
    settings = {**_SETTINGS, "channel": "nightly"}
    mock_client.updates.put_nowait(
        DeviceSnapshot(
            MachineStatus(93, 0),
            {},
            {},
            None,
            FirmwareStatus(settings, 2, 25, True, True),
        )
    )
    await hass.async_block_till_done()
    assert hass.states.is_state(channel, STATE_UNAVAILABLE)
    assert hass.states.is_state(check, STATE_UNAVAILABLE)
    mock_client.publish(93, True, settings)
    await hass.async_block_till_done()
    assert hass.states.is_state(channel, "nightly")
    assert not hass.states.is_state(check, STATE_UNAVAILABLE)


async def test_late_support(
    hass: HomeAssistant, setup_machine: MockConfigEntry, mock_client: FakeClient
) -> None:
    """A false legacy flag indicates support, not a component check result."""
    mock_client.updates.put_nowait(
        DeviceSnapshot(
            MachineStatus(93, 0),
            {"up": False},
            {},
            None,
            FirmwareStatus({}, None, None, False),
        )
    )
    await hass.async_block_till_done()
    for state in _states(hass, setup_machine):
        assert state.state == STATE_UNKNOWN
        assert state.attributes["device_class"] == "firmware"
        assert state.attributes["supported_features"] == (
            UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
        )
    mock_client.publish(93, True, _SETTINGS)
    await hass.async_block_till_done()
    assert len(hass.states.async_entity_ids(Platform.UPDATE)) == 3
    assert all(state.state == STATE_ON for state in _states(hass, setup_machine))


@pytest.mark.parametrize(
    ("display", "controller", "expected"),
    [
        (True, False, [STATE_ON, STATE_OFF, STATE_ON]),
        (False, True, [STATE_OFF, STATE_ON, STATE_ON]),
        (False, False, [STATE_OFF, STATE_OFF, STATE_OFF]),
        (False, None, [STATE_OFF, STATE_UNKNOWN, STATE_UNKNOWN]),
        (None, True, [STATE_UNKNOWN, STATE_ON, STATE_ON]),
    ],
)
async def test_version_pair(
    hass: HomeAssistant,
    setup_machine: MockConfigEntry,
    mock_client: FakeClient,
    display: bool | None,
    controller: bool | None,
    expected: list[str],
) -> None:
    """Different installed versions and partial flags must not imply a false match."""
    mock_client.publish(
        93,
        True,
        {
            **_SETTINGS,
            "controllerVersion": "v1",
            "displayUpdateAvailable": display,
            "controllerUpdateAvailable": controller,
        },
    )
    await hass.async_block_till_done()
    states = _states(hass, setup_machine)
    assert [state.state for state in states] == expected
    assert states[2].attributes["installed_version"] == "Display v2, Controller v1"


@pytest.mark.parametrize(
    ("phase", "updating", "flashed", "progress", "expected"),
    [
        (None, True, False, None, [None, None, None]),
        (1, True, True, 0, [0, None, 0]),
        (2, True, True, 35, [35, None, 35]),
        (3, True, True, 60, [None, 60, 60]),
        (4, True, True, 100, [100, 100, 100]),
        (4, False, False, 100, [None, None, None]),
        (5, False, False, None, [None, None, None]),
    ],
)
async def test_progress(
    hass: HomeAssistant,
    setup_machine: MockConfigEntry,
    mock_client: FakeClient,
    start: AsyncMock,
    phase: int | None,
    updating: bool,
    flashed: bool,
    progress: int | None,
    expected: list[int | None],
) -> None:
    """Show device-wide activity but percentages only for relevant phases."""
    mock_client.updates.put_nowait(
        DeviceSnapshot(
            MachineStatus(93, 0),
            {},
            {},
            None,
            FirmwareStatus(_SETTINGS, phase, progress, updating, flashed),
        )
    )
    await hass.async_block_till_done()
    states = _states(hass, setup_machine)
    assert all(state.attributes["in_progress"] is updating for state in states)
    assert [state.attributes["update_percentage"] for state in states] == expected
    if updating:
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call(
                Platform.UPDATE,
                "install",
                {ATTR_ENTITY_ID: states[0].entity_id},
                blocking=True,
            )
        assert err.value.translation_key == "update_in_progress"
        start.assert_not_awaited()


@pytest.mark.parametrize(
    ("index", "target"), [(0, "display"), (1, "controller"), (2, "both")]
)
async def test_install(
    hass: HomeAssistant,
    setup_machine: MockConfigEntry,
    mock_client: FakeClient,
    start: AsyncMock,
    index: int,
    target: str,
) -> None:
    """Route installs by target and translate client failures."""
    mock_client.publish(93, True, _SETTINGS)
    await hass.async_block_till_done()
    state = _states(hass, setup_machine)[index]
    assert state.attributes["installed_version"] == "v2"
    assert state.attributes["latest_version"] == "nightly-1"
    data = {ATTR_ENTITY_ID: state.entity_id}
    await hass.services.async_call(Platform.UPDATE, "install", data, blocking=True)
    start.assert_awaited_once_with(target)
    start.side_effect = GaggiMateDeviceError("busy")
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(Platform.UPDATE, "install", data, blocking=True)
    assert err.value.translation_key == "command_failed"


@pytest.mark.parametrize(
    ("settings", "options", "reason"),
    [
        ({"controllerVersion": ""}, {}, "no_update_available"),
        ({"latestVersion": " "}, {}, "no_update_available"),
        ({"latestVersion": "v2"}, {}, "no_update_available"),
        ({}, {"backup": True}, "backup_not_supported"),
        ({}, {"version": "v3"}, "specific_version_not_supported"),
    ],
)
async def test_install_rejected(
    hass: HomeAssistant,
    setup_machine: MockConfigEntry,
    mock_client: FakeClient,
    start: AsyncMock,
    settings: dict[str, object],
    options: dict[str, object],
    reason: str,
) -> None:
    """Reject unsafe or unsupported requests without touching firmware."""
    mock_client.publish(93, True, {**_SETTINGS, **settings})
    await hass.async_block_till_done()
    state = _states(hass, setup_machine)[2]
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            Platform.UPDATE,
            "install",
            {ATTR_ENTITY_ID: state.entity_id, **options},
            blocking=True,
        )
    assert err.value.translation_key == reason
    start.assert_not_awaited()
