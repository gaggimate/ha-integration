"""Translation files stay consistent with each other and with the entities the code creates (chg004)."""
from __future__ import annotations

import importlib
import inspect
import json
import re
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import SetupIntegration, settle, wait_until
from .fake_server import FakeGaggiMate
from .test_documented_entities import _synthetic_full_frames
from .test_identifier_stability import TABLE

COMPONENT = Path(__file__).resolve().parent.parent / "custom_components" / "gaggimate"
SLUG = re.compile(r"^[a-z0-9_]+$")
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")


def _code_names() -> dict[tuple[str, str], str]:
    """English names used in the code: description ``name=`` values and hand-written ``_english_name``s."""
    names: dict[tuple[str, str], str] = {}
    for platform in ("sensor", "binary_sensor", "switch", "select", "number", "button", "event", "update"):
        module = importlib.import_module(f"custom_components.gaggimate.{platform}")
        for value in vars(module).values():
            if isinstance(value, tuple) and value and all(hasattr(v, "key") and hasattr(v, "name") for v in value):
                for description in value:
                    names[(platform, description.key)] = description.name
            elif inspect.isclass(value) and value.__dict__.get("_english_name"):
                # HA's cached-property metaclass moves the class attribute value to ``__attr_translation_key``
                key = value.__dict__.get("__attr_translation_key", value.__dict__.get("_attr_translation_key"))
                names[(platform, key)] = value._english_name
    return names


CODE_NAMES = _code_names()


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


STRINGS = _load(COMPONENT / "strings.json")
EN = _load(COMPONENT / "translations" / "en.json")
DA = _load(COMPONENT / "translations" / "da.json")


def _leaves(node: Any, path: tuple[str, ...] = ()) -> dict[tuple[str, ...], Any]:
    """Flatten nested dicts to {key path: leaf value}; lists count as leaves."""
    if isinstance(node, dict):
        out: dict[tuple[str, ...], Any] = {}
        for key, value in node.items():
            out.update(_leaves(value, (*path, key)))
        return out
    return {path: node}


def test_strings_json_equals_en_json() -> None:
    assert STRINGS == EN


def test_da_has_same_key_paths_as_en() -> None:
    en_paths, da_paths = set(_leaves(EN)), set(_leaves(DA))
    assert sorted(en_paths - da_paths) == [], "missing in da.json"
    assert sorted(da_paths - en_paths) == [], "extra in da.json"


def test_da_has_same_placeholders_as_en() -> None:
    en, da = _leaves(EN), _leaves(DA)
    bad = [
        ".".join(path)
        for path, value in en.items()
        if path in da
        and isinstance(value, str)
        and set(PLACEHOLDER.findall(value)) != set(PLACEHOLDER.findall(str(da[path])))
    ]
    assert not bad, f"placeholder sets differ: {bad}"


def test_no_empty_values() -> None:
    for name, data in (("en", EN), ("da", DA)):
        empty = [".".join(p) for p, v in _leaves(data).items() if not isinstance(v, str) or not v.strip()]
        assert not empty, f"{name}.json has empty/non-string values: {empty}"


def test_entity_keys_are_valid_slugs() -> None:
    for name, data in (("en", EN), ("da", DA)):
        bad = sorted({part for path in _leaves(data["entity"]) for part in path if not SLUG.match(part)})
        assert not bad, f"{name}.json entity subtree has invalid keys: {bad}"


def test_entity_keys_equal_identity_table() -> None:
    """Without a running setup: the keys per platform equal the unique ID suffixes of the identity table."""
    expected: dict[str, set[str]] = {}
    for e in TABLE:
        expected.setdefault(e.entity_id.split(".")[0], set()).add(e.unique_suffix)
    for name, data in (("strings", STRINGS), ("en", EN), ("da", DA)):
        actual = {platform: set(keys) for platform, keys in data["entity"].items()}
        assert actual == expected, f"{name}: entity keys differ from the 77 created entities"
        for platform, keys in data["entity"].items():
            for key, value in keys.items():
                assert isinstance(value.get("name"), str) and value["name"], f"{name}: {platform}.{key} has no name"


async def test_entity_keys_and_english_names_match_created_entities(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    """Every created entity has a translation_key equal to its unique ID suffix, an en.json entry whose
    name equals the English name used in the code, and en.json has no entries for entities not created."""
    fake_gaggimate.state, fake_gaggimate.telemetry = _synthetic_full_frames()
    await setup_integration()
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, mock_config_entry.entry_id)
    assert len(entries) == 77

    created: set[tuple[str, str]] = set()
    problems: list[str] = []
    prefix = f"{fake_gaggimate.host}_"
    for entry in entries:
        suffix = entry.unique_id.removeprefix(prefix)
        if entry.translation_key != suffix:
            problems.append(f"{entry.entity_id}: translation_key {entry.translation_key!r} != {suffix!r}")
        created.add((entry.domain, suffix))
        en_name = EN["entity"].get(entry.domain, {}).get(suffix, {}).get("name")
        code_name = CODE_NAMES.get((entry.domain, suffix))
        if en_name != code_name:
            problems.append(f"{entry.entity_id}: en name {en_name!r} != code name {code_name!r}")
        # the English code name also drives the entity ID
        if entry.entity_id != f"{entry.domain}.{slugify(f'GaggiMate Test {code_name}')}":
            problems.append(f"{entry.entity_id}: ID does not follow the English code name {code_name!r}")
    in_json = {(platform, key) for platform, keys in EN["entity"].items() for key in keys}
    assert created == in_json
    assert not problems, "; ".join(problems)


# -- state keys and state_attributes (chg004 step 3) -----------------------------------------------------

TITLE_CASE_VALUES = {
    "Brewing", "Idle", "Hot Water", "Steam", "Active", "Inactive", "Connected", "Disconnected", "Warning", "Error",
    "Unknown", "Ready", "Starting", "Waiting",
}


def _entity_nodes(data: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    return [(p, k, v) for p, keys in data["entity"].items() for k, v in keys.items()]


def test_state_keys_equal_code_option_lists() -> None:
    from custom_components.gaggimate.sensor import LINK_TYPES, SCALE_SOURCES, SYSTEM_STATES

    for name, data in (("strings", STRINGS), ("en", EN), ("da", DA)):
        sensor = data["entity"]["sensor"]
        assert set(sensor["system_state"]["state"]) == set(SYSTEM_STATES), name
        assert set(sensor["link_type"]["state"]) == set(LINK_TYPES), name
        assert set(sensor["scale_source"]["state"]) == set(SCALE_SOURCES), name
        assert set(sensor["current_weight"]["state_attributes"]["source"]["state"]) == set(SCALE_SOURCES), name


def test_event_type_state_keys_equal_event_types() -> None:
    from custom_components.gaggimate.event import EVENTS

    for name, data in (("strings", STRINGS), ("en", EN), ("da", DA)):
        for description in EVENTS:
            node = data["entity"]["event"][description.key]["state_attributes"]["event_type"]["state"]
            assert set(node) == set(description.event_types), f"{name}: {description.key}"


def test_no_title_case_state_keys() -> None:
    """State keys are the raw lowercase slugs; display values like 'Brewing' never appear as keys."""
    for name, data in (("strings", STRINGS), ("en", EN), ("da", DA)):
        bad = []
        for path in _leaves(data["entity"]):
            for i, part in enumerate(path):
                if part == "state" and i + 1 < len(path):
                    key = path[i + 1]
                    if key in TITLE_CASE_VALUES or key != key.lower() or " " in key or not SLUG.match(key):
                        bad.append(".".join(path))
        assert not bad, f"{name}: non-slug state keys {bad}"


def test_en_and_da_carry_every_state_and_state_attribute_key() -> None:
    def collect(data: dict[str, Any]) -> set[tuple[str, ...]]:
        return {p for p in _leaves(data["entity"]) if "state" in p or "state_attributes" in p}

    en, da = collect(EN), collect(DA)
    assert en, "no state/state_attributes keys found"
    assert en == da
    assert collect(STRINGS) == en


async def _attributes(
    hass: HomeAssistant, entry: MockConfigEntry, domain: str, key: str, host: str
) -> dict[str, Any]:
    entity_id = er.async_get(hass).async_get_entity_id(domain, "gaggimate", f"{host}_{key}")
    assert entity_id, f"{domain}.{key} not registered"
    state = hass.states.get(entity_id)
    assert state is not None
    return dict(state.attributes)


async def test_translated_state_attributes_exist_on_entities(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    """Every state_attributes.<attr> in en.json is a real attribute of that entity in a state where it is present."""
    state, telemetry = _synthetic_full_frames()
    state["m"] = 1
    state["scaleSource"] = "bluetooth"
    state["sys"] = {"s": "error", "m": "Sensor fault", "c": 7}
    telemetry["process"] = {"a": 0, "s": "brew", "l": "Extraction", "e": 12000, "u": 0, "tt": "time", "pt": 30000, "pp": 12000}
    telemetry["cw"] = 18.2
    fake_gaggimate.state, fake_gaggimate.telemetry = state, telemetry
    coordinator = await setup_integration()
    await fake_gaggimate.push({"tp": "evt:brew:confirm", "warn": [{"k": "water_tank_low", "l": 2}]})
    await wait_until(lambda: coordinator.brew_confirm is not None)
    pending_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", "gaggimate", f"{fake_gaggimate.host}_brew_confirm_pending"
    )
    await wait_until(lambda: hass.states.get(pending_id).state == "on")
    await settle()

    host = fake_gaggimate.host
    checked = 0
    problems: list[str] = []
    for platform, key, node in _entity_nodes(EN):
        if platform in ("sensor", "binary_sensor") and "state_attributes" in node:
            attrs = await _attributes(hass, mock_config_entry, platform, key, host)
            if key.startswith("warning_"):
                continue  # covered below with explicit severity check
            for attr in node["state_attributes"]:
                checked += 1
                if attr not in attrs:
                    problems.append(f"{platform}.{key}: attribute {attr!r} missing from {sorted(attrs)}")
    assert not problems, "; ".join(problems)
    assert checked >= 6  # elapsed_seconds, mode_id, source, message, error_code, warnings

    warning_keys = [k for p, k, n in _entity_nodes(EN) if p == "sensor" and k.startswith("warning_")]
    assert len(warning_keys) == 8
    for key in warning_keys:
        attrs = await _attributes(hass, mock_config_entry, "sensor", key, host)
        for attr in EN["entity"]["sensor"][key]["state_attributes"]:
            assert attr in attrs, f"sensor.{key}: {attr} missing from {sorted(attrs)}"

    pending = await _attributes(hass, mock_config_entry, "binary_sensor", "brew_confirm_pending", host)
    assert pending["warnings"] and set(pending["warnings"][0]) >= {"key", "severity", "severity_level"}


async def test_translated_event_attributes_exist_on_events(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    from custom_components.gaggimate.event import EVENTS

    fake_gaggimate.keepalive = False
    await setup_integration()
    frames = {
        "shot_saved": {"tp": "evt:history-shot-saved", "id": 42},
        "shot_finished": {"tp": "evt:shot-finished-stats", "maxPressure": 9.5, "avgFlow": 2},
        "scale_disconnected": {"tp": "evt:scale:disconnect", "address": "AA:BB:CC:DD:EE:FF", "name": "Acaia"},
        "autotune_result": {"tp": "evt:autotune-result", "pid": "1.0,2.0,3.0"},
        "autotune_failed": {"tp": "evt:autotune-failed"},
    }
    all_types = {t for d in EVENTS for t in d.event_types}
    assert set(frames) == all_types
    seen: dict[str, set[str]] = {d.key: set() for d in EVENTS}
    for description in EVENTS:
        entity_id = er.async_get(hass).async_get_entity_id("event", "gaggimate", f"{fake_gaggimate.host}_{description.key}")
        assert entity_id
        translated = set(EN["entity"]["event"][description.key]["state_attributes"])
        for event_type in description.event_types:
            await fake_gaggimate.push(frames[event_type])
            await wait_until(lambda: hass.states.get(entity_id).attributes.get("event_type") == event_type)
            await settle(0.05)
            attrs = hass.states.get(entity_id).attributes
            assert attrs["event_type"] == event_type
            seen[description.key] |= {a for a in attrs if a in translated}
        assert seen[description.key] == translated, f"{description.key}: translated {translated} vs seen {seen[description.key]}"
