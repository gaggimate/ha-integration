"""Test the GaggiMate shot history action."""

from types import SimpleNamespace
from unittest.mock import Mock, call, create_autospec

from gaggimate_client import GaggiMateClient, GaggiMateDeviceError, ShotRecord
import probatio
import pytest
from pytest_homeassistant.common import MockConfigEntry, MockUser

from homeassistant.components.gaggimate.const import DOMAIN
from homeassistant.components.gaggimate.services import (
    GaggiMateService,
    GaggiMateServiceArgument,
    async_setup_services,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)


@pytest.fixture(autouse=True)
def register_services(hass: HomeAssistant) -> None:
    """Register the action independently of integration setup."""
    async_setup_services(hass)


def _add_machine(hass: HomeAssistant, title: str) -> Mock:
    """Add a loaded entry exposing the service's coordinator contract."""
    client = create_autospec(GaggiMateClient, instance=True, spec_set=True)
    entry = MockConfigEntry(domain=DOMAIN, title=title, state=ConfigEntryState.LOADED)
    entry.runtime_data = SimpleNamespace(client=client)
    entry.add_to_hass(hass)
    return client


def _shot(shot_id: int | str, timestamp: int) -> ShotRecord:
    return ShotRecord(shot_id, timestamp, duration_ms=0, rating=0, flags=0)


async def test_trim_in_retention_order(hass: HomeAssistant) -> None:
    """Use timestamp first, then numeric ID, and skip notes by default."""
    client = _add_machine(hass, "Kitchen")
    client.fetch_history.return_value = [
        _shot("10", 1),
        _shot(20, 0),
        _shot(2, 1),
        _shot(1, 2),
    ]

    await hass.services.async_call(
        DOMAIN,
        GaggiMateService.TRIM_SHOT_HISTORY,
        {GaggiMateServiceArgument.MAX_SHOTS: 1},
        blocking=True,
    )

    client.get_history_notes.assert_not_awaited()
    assert client.delete_history_item.await_args_list == [call(20), call(2), call("10")]


async def test_trim_keeps_annotated_and_unchecked_shots(hass: HomeAssistant) -> None:
    """Read all notes before deleting and exclude protected shots from retention."""
    client = _add_machine(hass, "Kitchen")
    client.fetch_history.return_value = [
        _shot(shot_id, shot_id) for shot_id in range(1, 8)
    ]
    client.get_history_notes.side_effect = [
        {"notes": "Keep this"},
        {"beanType": "Decaf"},
        {"grindSetting": "Fine"},
        {"rating": 5},
        GaggiMateDeviceError("Unreadable notes"),
        {"rating": 0, "notes": ""},
        {},
    ]

    with pytest.raises(HomeAssistantError) as exc_info:
        await hass.services.async_call(
            DOMAIN,
            GaggiMateService.TRIM_SHOT_HISTORY,
            {
                GaggiMateServiceArgument.MAX_SHOTS: 1,
                GaggiMateServiceArgument.KEEP_ANNOTATED: True,
            },
            blocking=True,
        )

    assert exc_info.value.translation_key == "trim_problems"
    assert exc_info.value.translation_placeholders == {"machines": "Kitchen"}
    assert client.mock_calls == [
        call.fetch_history(),
        *(call.get_history_notes(shot_id) for shot_id in range(1, 8)),
        call.delete_history_item(6),
    ]


async def test_trim_isolates_machine_failures(hass: HomeAssistant) -> None:
    """Skip a failed history read and continue after a failed deletion."""
    unreadable = _add_machine(hass, "Unreadable")
    unreadable.fetch_history.side_effect = GaggiMateDeviceError("Unreadable history")
    partial = _add_machine(hass, "Partial")
    partial.fetch_history.return_value = [_shot(1, 1), _shot(2, 2), _shot(3, 3)]
    partial.delete_history_item.side_effect = [GaggiMateDeviceError("Rejected"), None]
    healthy = _add_machine(hass, "Healthy")
    healthy.fetch_history.return_value = [_shot(4, 1), _shot(5, 2)]

    with pytest.raises(HomeAssistantError) as exc_info:
        await hass.services.async_call(
            DOMAIN,
            GaggiMateService.TRIM_SHOT_HISTORY,
            {GaggiMateServiceArgument.MAX_SHOTS: 1},
            blocking=True,
        )

    assert exc_info.value.translation_key == "trim_problems"
    assert exc_info.value.translation_placeholders == {
        "machines": "Unreadable, Partial"
    }
    unreadable.delete_history_item.assert_not_awaited()
    assert partial.delete_history_item.await_args_list == [call(1), call(2)]
    healthy.delete_history_item.assert_awaited_once_with(4)


async def test_trim_rejects_zero(hass: HomeAssistant) -> None:
    """Reject a zero retention limit before reading history."""
    client = _add_machine(hass, "Kitchen")
    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            GaggiMateService.TRIM_SHOT_HISTORY,
            {GaggiMateServiceArgument.MAX_SHOTS: 0},
            blocking=True,
        )
    client.fetch_history.assert_not_awaited()


async def test_trim_requires_admin(
    hass: HomeAssistant, hass_read_only_user: MockUser
) -> None:
    """Reject non-admin callers before reading history."""
    client = _add_machine(hass, "Kitchen")
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            GaggiMateService.TRIM_SHOT_HISTORY,
            {GaggiMateServiceArgument.MAX_SHOTS: 1},
            blocking=True,
            context=Context(user_id=hass_read_only_user.id),
        )
    client.fetch_history.assert_not_awaited()


async def test_trim_without_loaded_machines(hass: HomeAssistant) -> None:
    """Report when no machine is loaded."""
    with pytest.raises(ServiceValidationError) as exc_info:
        await hass.services.async_call(
            DOMAIN,
            GaggiMateService.TRIM_SHOT_HISTORY,
            {GaggiMateServiceArgument.MAX_SHOTS: 1},
            blocking=True,
        )
    assert exc_info.value.translation_key == "no_devices"
