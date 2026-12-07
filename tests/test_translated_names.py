"""Display names are translatable but entity IDs, states and attributes never depend on the language (chg004)."""
from __future__ import annotations

import json
from pathlib import Path

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import SetupIntegration, wait_until
from .fake_server import FakeGaggiMate
from .test_documented_entities import _synthetic_full_frames
from .test_identifier_stability import TABLE, collect_problems

TRANSLATIONS = Path(__file__).resolve().parent.parent / "custom_components" / "gaggimate" / "translations"
EN = json.loads((TRANSLATIONS / "en.json").read_text(encoding="utf-8"))["entity"]
DA = json.loads((TRANSLATIONS / "da.json").read_text(encoding="utf-8"))["entity"]
DEVICE = "GaggiMate Test"
PLATFORMS = {"sensor", "binary_sensor", "switch", "select", "number", "button", "event", "update"}


def _friendly_names(hass: HomeAssistant, names: dict[str, dict]) -> tuple[dict[str, str], set[tuple[str, str]]]:
    """Return ({entity_id: wrong friendly name}, {(platform, suffix) compared}) for enabled TABLE entities."""
    wrong: dict[str, str] = {}
    compared: set[tuple[str, str]] = set()
    for e in TABLE:
        if e.disabled:
            continue
        platform = e.entity_id.split(".")[0]
        expected = f"{DEVICE} {names[platform][e.unique_suffix]['name']}"
        actual = hass.states.get(e.entity_id).attributes["friendly_name"]
        compared.add((platform, e.unique_suffix))
        if actual != expected:
            wrong[e.entity_id] = actual
    return wrong, compared


async def test_danish_keeps_all_identifiers_and_translates_names(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    hass.config.language = "da"
    fake_gaggimate.state, fake_gaggimate.telemetry = _synthetic_full_frames()
    await setup_integration()

    # IDs, unique IDs, states, attributes, options, categories, device classes equal the English baseline
    problems = collect_problems(hass, mock_config_entry.entry_id, fake_gaggimate.host)
    assert not problems, "; ".join(problems)

    # friendly names are the Danish texts, for every enabled entity of every platform
    wrong, compared = _friendly_names(hass, DA)
    assert not wrong, f"friendly names differ from da.json: {wrong}"
    assert {p for p, _ in compared} == PLATFORMS

    # at least one name per platform really differs from English (translation is not a no-op)
    for platform in PLATFORMS:
        assert any(
            DA[platform][s]["name"] != EN[platform][s]["name"] for p, s in compared if p == platform
        ), f"no Danish name differs from English for {platform}"
    assert hass.states.get("sensor.gaggimate_test_current_temperature").attributes["friendly_name"] == (
        "GaggiMate Test Nuværende temperatur"
    )


async def test_regenerate_entity_id_returns_current_id_under_danish(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    """HA's own ID regeneration (used by the rename-entity-IDs UI) yields the existing ID for all 77 entries."""
    hass.config.language = "da"
    fake_gaggimate.state, fake_gaggimate.telemetry = _synthetic_full_frames()
    await setup_integration()
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, mock_config_entry.entry_id)
    assert len(entries) == 77
    changed = {e.entity_id: registry.async_regenerate_entity_id(e) for e in entries}
    changed = {old: new for old, new in changed.items() if old != new}
    assert not changed, f"regeneration would rename: {changed}"


async def test_late_gated_entities_get_english_ids_under_danish(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    hass.config.language = "da"
    await setup_integration()
    late = {
        "switch.gaggimate_test_grind_by_weight": ("grind_by_weight", "switch"),
        "number.gaggimate_test_grind_target_weight": ("grind_target_weight", "number"),
        "binary_sensor.gaggimate_test_tank_level_low": ("tank_level_low", "binary_sensor"),
        "binary_sensor.gaggimate_test_steam_boiler_low": ("steam_boiler_low", "binary_sensor"),
    }
    assert all(hass.states.get(eid) is None for eid in late), "premise: these entities do not exist yet"

    await fake_gaggimate.push_state(bta=1, gtv=40.0, htl=True, tlo=True, hsl=True, sbl=False)
    await wait_until(lambda: all(hass.states.get(eid) is not None for eid in late))

    registry = er.async_get(hass)
    for eid, (suffix, platform) in late.items():
        entry = registry.async_get(eid)
        assert entry.unique_id == f"{fake_gaggimate.host}_{suffix}"
        assert hass.states.get(eid).attributes["friendly_name"] == f"{DEVICE} {DA[platform][suffix]['name']}"


async def test_entry_created_in_english_keeps_ids_after_reload_under_danish(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    fake_gaggimate.state, fake_gaggimate.telemetry = _synthetic_full_frames()
    await setup_integration()
    assert not collect_problems(hass, mock_config_entry.entry_id, fake_gaggimate.host)

    hass.config.language = "da"
    assert await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data["gaggimate"][mock_config_entry.entry_id]
    await wait_until(lambda: coordinator.available and bool(coordinator.profiles) and bool(coordinator.ota_settings))
    await wait_until(lambda: hass.states.get("sensor.gaggimate_test_current_temperature").state == "93.4")

    problems = collect_problems(hass, mock_config_entry.entry_id, fake_gaggimate.host)
    assert not problems, "; ".join(problems)
    wrong, _ = _friendly_names(hass, DA)
    assert not wrong, f"friendly names not Danish after reload: {wrong}"


async def test_language_without_translation_falls_back_to_english(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    hass.config.language = "de"
    fake_gaggimate.state, fake_gaggimate.telemetry = _synthetic_full_frames()
    await setup_integration()
    problems = collect_problems(hass, mock_config_entry.entry_id, fake_gaggimate.host)
    assert not problems, "; ".join(problems)
    wrong, _ = _friendly_names(hass, EN)
    assert not wrong, f"friendly names are not English under de: {wrong}"
