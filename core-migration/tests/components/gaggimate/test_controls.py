"""Exercise GaggiMate buttons, numbers, switches and selects via HA services."""

from dataclasses import dataclass
from unittest.mock import AsyncMock, call, patch

from gaggimate_client import (
    DeviceSnapshot,
    FirmwareStatus,
    GaggiMateConnectionError,
    MachineStatus,
)
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.gaggimate.const import DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er

from .conftest import FakeClient


@dataclass
class Machine:
    """Drive the fake stream and find entities by their public registry IDs."""

    hass: HomeAssistant
    client: FakeClient
    entry: MockConfigEntry

    def entity_id(self, platform: Platform, key: str) -> str | None:
        """Look up an entity even when disabled."""
        return er.async_get(self.hass).async_get_entity_id(
            platform, DOMAIN, f"{self.entry.entry_id}_{key}"
        )

    def state(self, platform: Platform, key: str) -> State:
        """Get a registered, enabled control."""
        entity_id = self.entity_id(platform, key)
        assert entity_id is not None
        state = self.hass.states.get(entity_id)
        assert state is not None
        return state

    async def publish(
        self,
        fields: dict[str, object],
        *,
        profiles: dict[str, str] | None = None,
        confirmation: tuple[dict[str, object], ...] | None = None,
    ) -> None:
        """Send a new snapshot without changing the measured temperature."""
        self.client.updates.put_nowait(
            DeviceSnapshot(
                MachineStatus(93, 0),
                {"cp": True, **fields},
                profiles or {},
                confirmation,
                FirmwareStatus({}, None, None, False),
            )
        )
        await self.hass.async_block_till_done()

    async def invoke(
        self, platform: Platform, key: str, service: str, **data: object
    ) -> None:
        """Invoke a service on just the requested entity."""
        entity_id = self.state(platform, key).entity_id
        await self.hass.services.async_call(
            platform, service, {ATTR_ENTITY_ID: entity_id, **data}, blocking=True
        )


@pytest.fixture
async def machine(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_client: FakeClient
) -> Machine:
    """Start with no optional capabilities reported."""
    mock_config_entry.add_to_hass(hass)
    mock_client.publish(93, True)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    return Machine(hass, mock_client, mock_config_entry)


@pytest.mark.parametrize(
    ("key", "method"),
    [
        ("brew_start", "start_brew"),
        ("brew_stop", "stop_brew"),
        ("flush", "start_flush"),
        ("flush_stop", "stop_flush"),
        ("process_clear", "clear_process"),
    ],
)
async def test_button_command(machine: Machine, key: str, method: str) -> None:
    """Route ordinary presses without any warning override."""
    with patch.object(
        machine.client, method, new_callable=AsyncMock, create=True
    ) as command:
        await machine.invoke(Platform.BUTTON, key, "press")
        command.assert_awaited_once_with()


async def test_brew_confirmation(machine: Machine) -> None:
    """Allow an explicit override or cancellation only while confirmation is pending."""
    keys = ("brew_confirm", "brew_confirm_cancel")
    for key in keys:
        assert machine.state(Platform.BUTTON, key).state == STATE_UNAVAILABLE
    await machine.publish({}, confirmation=({"k": "water", "l": 2},))
    with (
        patch.object(
            machine.client, "start_brew", new_callable=AsyncMock, create=True
        ) as brew,
        patch.object(
            machine.client,
            "cancel_brew_confirmation",
            new_callable=AsyncMock,
            create=True,
        ) as cancel,
    ):
        await machine.invoke(Platform.BUTTON, keys[0], "press")
        brew.assert_awaited_once_with(ignore_warnings=True)
        cancel.assert_not_awaited()
        await machine.invoke(Platform.BUTTON, keys[1], "press")
        cancel.assert_awaited_once_with()
    await machine.publish({})
    for key in keys:
        assert machine.state(Platform.BUTTON, key).state == STATE_UNAVAILABLE


@pytest.mark.parametrize("kind", ["backflush", "descaling"])
async def test_cleaning_buttons(machine: Machine, kind: str) -> None:
    """Discover cleaning controls late and require opt-in for starting a cycle."""
    start = f"{kind}_start"
    complete = f"{kind}_complete"
    assert machine.entity_id(Platform.BUTTON, start) is None
    assert machine.entity_id(Platform.BUTTON, complete) is None
    await machine.publish({"warn": [{"k": kind, "a": False}]})
    entity_id = machine.entity_id(Platform.BUTTON, start)
    assert entity_id is not None
    registered = er.async_get(machine.hass).async_get(entity_id)
    assert registered is not None
    assert registered.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert machine.hass.states.get(entity_id) is None
    with patch.object(
        machine.client, "complete_cleaning", new_callable=AsyncMock, create=True
    ) as command:
        await machine.invoke(Platform.BUTTON, complete, "press")
        command.assert_awaited_once_with(kind)


async def test_tare_and_command_failure(machine: Machine) -> None:
    """Bluetooth alone cannot enable tare; translate a failed wired tare."""
    await machine.publish({"bc": True, "hs": False})
    assert machine.entity_id(Platform.BUTTON, "tare_scale") is None
    await machine.publish({"hs": True})
    entity_id = machine.entity_id(Platform.BUTTON, "tare_scale")
    await machine.publish({"hs": False})
    assert machine.state(Platform.BUTTON, "tare_scale").state == STATE_UNAVAILABLE
    with patch.object(
        machine.client, "tare_scale", new_callable=AsyncMock, create=True
    ) as tare:
        await machine.invoke(Platform.BUTTON, "tare_scale", "press")
        tare.assert_not_awaited()
    await machine.publish({"hs": True})
    assert machine.entity_id(Platform.BUTTON, "tare_scale") == entity_id
    with (
        patch.object(
            machine.client,
            "tare_scale",
            new_callable=AsyncMock,
            create=True,
            side_effect=GaggiMateConnectionError("offline"),
        ) as command,
        pytest.raises(HomeAssistantError) as err,
    ):
        await machine.invoke(Platform.BUTTON, "tare_scale", "press")
    command.assert_awaited_once_with()
    assert err.value.translation_domain == DOMAIN
    assert err.value.translation_key == "command_failed"


async def test_temperature_number(machine: Machine) -> None:
    """Validate bounds before sending and wait for reported temperatures."""
    key = "target_temperature_setpoint"
    assert machine.state(Platform.NUMBER, key).state == STATE_UNKNOWN
    await machine.publish({"tt": 92})
    with patch.object(
        machine.client, "set_temperature", new_callable=AsyncMock, create=True
    ) as command:
        with pytest.raises(ServiceValidationError):
            await machine.invoke(Platform.NUMBER, key, "set_value", value=161)
        command.assert_not_awaited()
        await machine.invoke(Platform.NUMBER, key, "set_value", value=95)
        command.assert_awaited_once_with(95)
        assert float(machine.state(Platform.NUMBER, key).state) == 92
    await machine.publish({"tt": 95})
    assert float(machine.state(Platform.NUMBER, key).state) == 95


async def test_grind_numbers(machine: Machine) -> None:
    """Distinguish millisecond telemetry, second commands and half-gram targets."""
    duration = "grind_target_duration"
    weight = "grind_target_weight"
    fields: dict[str, object] = {"gt": 0, "gtd": 12000, "gtv": 18, "bta": False}
    assert machine.entity_id(Platform.NUMBER, duration) is None
    await machine.publish(fields)
    assert float(machine.state(Platform.NUMBER, duration).state) == 12
    assert machine.entity_id(Platform.NUMBER, weight) is None
    await machine.publish({**fields, "bta": True})
    assert machine.state(Platform.NUMBER, weight).state == STATE_UNAVAILABLE
    with patch.object(
        machine.client, "set_grind_target", new_callable=AsyncMock, create=True
    ) as command:
        await machine.invoke(Platform.NUMBER, duration, "set_value", value=15)
        await machine.publish({**fields, "bta": True, "gt": 1})
        assert machine.state(Platform.NUMBER, duration).state == STATE_UNAVAILABLE
        target = machine.state(Platform.NUMBER, weight)
        assert float(target.state) == 18
        assert target.attributes["step"] == 0.5
        await machine.invoke(Platform.NUMBER, weight, "set_value", value=18.5)
        assert command.await_args_list == [call("duration", 15), call("weight", 18.5)]


@pytest.mark.parametrize(
    ("key", "method", "field", "enabled", "disabled"),
    [
        ("power", "set_mode", "m", 1, 0),
        ("steam_heater", "set_steam_heater", "sa", True, False),
        ("grind", "set_grinding", "gact", True, False),
        ("grind_by_weight", "set_grind_by_weight", "gt", True, False),
    ],
)
async def test_switch_commands(
    machine: Machine, key: str, method: str, field: str, enabled: int, disabled: int
) -> None:
    """Each switch routes both commands and follows pushed state, not requests."""
    if key == "power":
        assert machine.state(Platform.SWITCH, key).state == STATE_UNKNOWN
    else:
        assert machine.entity_id(Platform.SWITCH, key) is None
    fields = {"db": True, "bta": True}
    await machine.publish(
        {**fields, field: disabled if field == "sa" else int(disabled)}
    )
    with patch.object(
        machine.client, method, new_callable=AsyncMock, create=True
    ) as command:
        await machine.invoke(Platform.SWITCH, key, "turn_on")
        assert machine.state(Platform.SWITCH, key).state == STATE_OFF
        await machine.publish(
            {**fields, field: enabled if field == "sa" else int(enabled)}
        )
        assert machine.state(Platform.SWITCH, key).state == STATE_ON
        await machine.invoke(Platform.SWITCH, key, "turn_off")
        assert command.await_args_list == [call(enabled), call(disabled)]
        assert type(command.await_args_list[0].args[0]) is type(enabled)


async def test_mode_options(machine: Machine) -> None:
    """Dual boilers must not offer or send single-boiler mode commands."""
    key = "mode_select"
    await machine.publish({"db": False, "m": 2})
    assert machine.state(Platform.SELECT, key).state == "steam"
    assert machine.state(Platform.SWITCH, "power").state == STATE_ON
    with patch.object(
        machine.client, "set_mode", new_callable=AsyncMock, create=True
    ) as command:
        await machine.invoke(Platform.SELECT, key, "select_option", option="hot_water")
        await machine.publish({"db": True, "m": 2})
        mode = machine.state(Platform.SELECT, key)
        assert mode.state == STATE_UNKNOWN
        assert mode.attributes["options"] == ["standby", "brew", "grind"]
        with pytest.raises(ServiceValidationError):
            await machine.invoke(Platform.SELECT, key, "select_option", option="steam")
        await machine.invoke(Platform.SELECT, key, "select_option", option="grind")
        assert command.await_args_list == [call(3), call(4)]


async def test_profile_refresh(machine: Machine) -> None:
    """Resolve labels to device IDs and reject stale options after a refresh."""
    key = "profile_select"
    await machine.publish({"puid": "a"}, profiles={"Lever": "a", "Classic": "b"})
    assert machine.state(Platform.SELECT, key).state == "Lever"
    with patch.object(
        machine.client, "select_profile", new_callable=AsyncMock, create=True
    ) as command:
        await machine.invoke(Platform.SELECT, key, "select_option", option="Classic")
        await machine.publish({"puid": "a"}, profiles={"Classic": "c"})
        assert machine.state(Platform.SELECT, key).state == STATE_UNKNOWN
        with pytest.raises(ServiceValidationError):
            await machine.invoke(Platform.SELECT, key, "select_option", option="Lever")
        await machine.invoke(Platform.SELECT, key, "select_option", option="Classic")
        assert command.await_args_list == [call("b"), call("c")]
