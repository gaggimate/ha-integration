"""Translated error messages (chg004 step 4): keys exist, placeholders match, text is readable in any language."""
from __future__ import annotations

import json
import re
import string
from pathlib import Path
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry
from unittest.mock import patch

from custom_components.gaggimate.const import DOMAIN
from custom_components.gaggimate.history import async_trim_shot_history

from .conftest import SetupIntegration
from .fake_server import FakeGaggiMate

COMPONENT = Path(__file__).resolve().parent.parent / "custom_components" / "gaggimate"
TRANSLATION_FILES = {
    "strings": COMPONENT / "strings.json",
    "en": COMPONENT / "translations" / "en.json",
    "da": COMPONENT / "translations" / "da.json",
}
GRIND_KINDS = ("duration", "weight")


def _exceptions(name: str) -> dict[str, dict[str, str]]:
    return json.loads(TRANSLATION_FILES[name].read_text(encoding="utf-8"))["exceptions"]


def _placeholders(text: str) -> set[str]:
    return {f for _, f, _, _ in string.Formatter().parse(text) if f}


def _raised_keys() -> set[str]:
    """Every translation key raised in the integration's source (literal and the dynamic grind keys)."""
    keys: set[str] = set()
    for path in COMPONENT.glob("*.py"):
        src = path.read_text(encoding="utf-8")
        keys.update(re.findall(r'translation_key="([a-z_]+)"', src))
        keys.update(re.findall(r'_update_failed\(\s*"([a-z_]+)"', src))
    assert "not_ready" in keys  # multi-line call is picked up
    # dynamic keys (f-strings) are expanded explicitly, the f-string patterns must still exist in the source
    coordinator = (COMPONENT / "coordinator.py").read_text(encoding="utf-8")
    assert 'f"grind_{kind}_unknown"' in coordinator
    assert 'f"grind_not_{kind}"' in coordinator
    for kind in GRIND_KINDS:
        keys.add(f"grind_{kind}_unknown")
        keys.add(f"grind_not_{kind}")
    return keys


# -- static checks on the JSON files ------------------------------------------------------


@pytest.mark.parametrize("name", TRANSLATION_FILES)
def test_every_raised_key_exists_and_no_orphans(name: str) -> None:
    exceptions = _exceptions(name)
    raised = _raised_keys()
    assert raised - set(exceptions) == set(), f"{name}.json lacks keys raised in the code"
    assert set(exceptions) - raised == set(), f"{name}.json has exception keys nothing raises"
    for key, value in exceptions.items():
        assert value["message"].strip(), f"{name}.json {key} is empty"


def test_placeholder_sets_identical_across_files() -> None:
    base = {k: _placeholders(v["message"]) for k, v in _exceptions("strings").items()}
    for name in ("en", "da"):
        other = {k: _placeholders(v["message"]) for k, v in _exceptions(name).items()}
        assert other == base, f"{name}.json placeholders differ from strings.json"


def test_expected_placeholders() -> None:
    ph = {k: _placeholders(v["message"]) for k, v in _exceptions("strings").items()}
    assert ph["not_ready"] == {"state", "message"}
    assert ph["device_error"] == {"error"}
    assert ph["send_failed"] == {"error"}
    assert ph["setup_cannot_connect"] == {"error"}
    assert ph["trim_problems"] == {"problems"}
    for key in ("invalid_mode_option", "profile_not_found", "invalid_update_channel"):
        assert ph[key] == {"option"}
    assert ph["not_connected"] == set()
    assert ph["update_running"] == set()


def test_strings_equal_en() -> None:
    assert _exceptions("strings") == _exceptions("en")


# -- runtime errors ------------------------------------------------------------------------


def _check(err: BaseException, key: str, **placeholders: str) -> None:
    assert isinstance(err, HomeAssistantError)
    assert err.translation_domain == DOMAIN
    assert err.translation_key == key
    assert (err.translation_placeholders or {}) == placeholders


def _set_data(coordinator: Any, **changes: Any) -> None:
    coordinator.data = {**(coordinator.data or {}), **changes}


async def test_no_devices_error_without_translations_loaded() -> None:
    with pytest.raises(HomeAssistantError) as exc:
        await async_trim_shot_history([], 5, False)
    assert exc.value.translation_domain == "gaggimate"
    assert exc.value.translation_key == "no_devices"


async def test_no_devices_error_text_english(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()  # loads the integration's translations
    with pytest.raises(HomeAssistantError) as exc:
        await async_trim_shot_history([], 5, False)
    assert str(exc.value) == "No GaggiMate devices are configured"


async def test_not_ready_key_and_placeholders(
    fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    coordinator = await setup_integration()
    _set_data(coordinator, sys={"s": "error", "m": "Boiler fault"})
    with pytest.raises(UpdateFailed) as exc:
        await coordinator.set_mode(1)
    _check(exc.value, "not_ready", state="error", message="Boiler fault")


async def test_device_error_key_and_placeholders(
    fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    coordinator = await setup_integration()
    with pytest.raises(UpdateFailed) as exc:
        await coordinator.select_profile("does-not-exist")
    _check(exc.value, "device_error", error="Profile not found")


async def test_not_connected_key(
    fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    coordinator = await setup_integration()
    coordinator._ws = None
    with patch.object(coordinator, "_schedule_reconnect"):
        with pytest.raises(UpdateFailed) as exc:
            await coordinator.send_message({"tp": "x"})
    _check(exc.value, "not_connected")


@pytest.mark.parametrize("kind", GRIND_KINDS)
async def test_grind_unknown_key(
    kind: str, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    coordinator = await setup_integration()
    by_weight = 1 if kind == "weight" else 0
    data = dict(coordinator.data)
    data.pop("gtd", None)
    data.pop("gtv", None)
    data["gt"] = by_weight
    coordinator.data = data
    with pytest.raises(UpdateFailed) as exc:
        await coordinator.set_grind_target(kind, 20)
    _check(exc.value, f"grind_{kind}_unknown")


@pytest.mark.parametrize("kind", GRIND_KINDS)
async def test_grind_not_kind_key(
    kind: str, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    coordinator = await setup_integration()
    # target type is the other one
    _set_data(coordinator, gt=0 if kind == "weight" else 1)
    with pytest.raises(UpdateFailed) as exc:
        await coordinator.set_grind_target(kind, 20)
    _check(exc.value, f"grind_not_{kind}")


async def test_update_running_key(
    fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    coordinator = await setup_integration()
    with patch.object(type(coordinator), "ota_updating", property(lambda self: True)):
        with pytest.raises(UpdateFailed) as exc:
            await coordinator.check_for_updates()
    _check(exc.value, "update_running")


def _entity(hass: HomeAssistant, entity_id: str) -> Any:
    return hass.data["entity_components"]["select"].get_entity(entity_id)


@pytest.mark.parametrize(
    ("entity_id", "key"),
    [
        ("select.gaggimate_test_mode", "invalid_mode_option"),
        ("select.gaggimate_test_profile", "profile_not_found"),
        ("select.gaggimate_test_update_channel", "invalid_update_channel"),
    ],
)
async def test_select_option_errors(
    entity_id: str,
    key: str,
    hass: HomeAssistant,
    fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    entity = _entity(hass, entity_id)
    assert entity is not None
    with pytest.raises(ServiceValidationError) as exc:
        await entity.async_select_option("Bogus {x}")
    _check(exc.value, key, option="Bogus {x}")


async def test_trim_problems_key_and_placeholders(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    coordinator = await setup_integration()
    with patch(
        "custom_components.gaggimate.history._trim_device", side_effect=RuntimeError("boom")
    ):
        with pytest.raises(HomeAssistantError) as exc:
            await async_trim_shot_history([coordinator], 5, False)
    _check(exc.value, "trim_problems", problems=f"{coordinator.host}: boom")


# -- rendered text -------------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "da"])
async def test_str_is_readable_in_language(
    language: str,
    hass: HomeAssistant,
    fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    hass.config.language = language
    coordinator = await setup_integration()
    _set_data(coordinator, sys={"s": "error", "m": "Boiler fault"})
    with pytest.raises(UpdateFailed) as exc:
        await coordinator.set_mode(1)
    text = str(exc.value)
    assert text != "not_ready"
    assert "not_ready" not in text
    assert "{" not in text
    assert "error" in text and "Boiler fault" in text
    if language == "en":
        assert text == "GaggiMate is not ready (state: error: Boiler fault)"


async def test_str_english_for_parameterless_error(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    coordinator = await setup_integration()
    with patch.object(type(coordinator), "ota_updating", property(lambda self: True)):
        with pytest.raises(UpdateFailed) as exc:
            await coordinator.check_for_updates()
    assert str(exc.value) == "A firmware update is already running"


async def test_braces_in_device_text_are_literal(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    coordinator = await setup_integration()
    _set_data(coordinator, sys={"s": "error", "m": "bad {x} and {0}"})
    with pytest.raises(UpdateFailed) as exc:
        await coordinator.set_mode(1)
    assert str(exc.value) == "GaggiMate is not ready (state: error: bad {x} and {0})"

    fake_gaggimate.history_delete_errors["7"] = "oops {x}"
    from custom_components.gaggimate.const import MSG_TYPE_HISTORY_DELETE

    with pytest.raises(UpdateFailed) as exc2:
        await coordinator._request({"tp": MSG_TYPE_HISTORY_DELETE, "id": "7"})
    assert str(exc2.value) == "GaggiMate reported an error: oops {x}"


# -- setup failure -------------------------------------------------------------------------


async def test_setup_failure_retries_with_translated_error(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={"host": fake_gaggimate.host, "port": fake_gaggimate.port})
    entry.add_to_hass(hass)
    with patch(
        "custom_components.gaggimate.GaggiMateCoordinator.async_start",
        side_effect=UpdateFailed("down {x}"),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_failure_exception_carries_key(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate
) -> None:
    from custom_components.gaggimate import async_setup_entry

    entry = MockConfigEntry(domain=DOMAIN, data={"host": fake_gaggimate.host, "port": fake_gaggimate.port})
    entry.add_to_hass(hass)
    with patch(
        "custom_components.gaggimate.GaggiMateCoordinator.async_start",
        side_effect=RuntimeError("down {x}"),
    ):
        with pytest.raises(ConfigEntryNotReady) as exc:
            await async_setup_entry(hass, entry)
    _check(exc.value, "setup_cannot_connect", error="down {x}")
    assert isinstance(exc.value.__cause__, RuntimeError)
