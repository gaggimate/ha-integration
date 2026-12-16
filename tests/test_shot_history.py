"""Shot detail retrieval and Shot Notes service tests."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry
import voluptuous as vol

from custom_components.gaggimate.const import DOMAIN

from .conftest import SetupIntegration, wait_until
from .fake_server import FakeGaggiMate
from .index_bin import FLAG_DELETED, build_entry, build_index


async def _details(hass: HomeAssistant, **data):
    return await hass.services.async_call(
        DOMAIN, "get_shot_details", data, blocking=True, return_response=True
    )


async def _set_notes(hass: HomeAssistant, shot_id: int, **data) -> None:
    await hass.services.async_call(
        DOMAIN, "set_shot_notes", {"shot_id": shot_id, **data}, blocking=True
    )


async def test_shot_details_summary_and_notes(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([
        build_entry(7, 1770000000, duration=28500, volume=365, rating=2,
                    profile_id="espresso", profile_name="Caf\u00e9", avg_temp=934,
                    max_pressure=91, avg_flow=145),
        build_entry(8, 1770000100),
    ])
    notes = {"rating": 4, "beanType": "Blend", "grindSetting": "12", "notes": "Balanced", "doseIn": "18"}
    fake_gaggimate.notes["7"] = notes
    assert await _details(hass, shot_id="7") == {
        "shot": {
            "id": 7, "timestamp": 1770000000, "duration_ms": 28500,
            "profile_id": "espresso", "profile_name": "Caf\u00e9", "weight_g": 36.5,
            "avg_temperature_c": 93.4, "max_pressure_bar": 9.1, "avg_flow_ml_s": 1.45,
            "rating": 4, "notes": notes,
        }
    }
    assert fake_gaggimate.requests_of("req:history:notes:get")[-1]["id"] == "7"
    assert fake_gaggimate.requests_of("req:history:delete") == []


async def test_latest_shot_details_ordering_and_missing_aggregates(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([
        build_entry(6, 200, rating=3, avg_temp=0, max_pressure=0, avg_flow=0),
        build_entry(5, 200),
        build_entry(99, 1),
        build_entry(7, 300, flags=FLAG_DELETED),
    ])
    result = await _details(hass)
    assert result["shot"]["id"] == 6
    assert result["shot"]["rating"] == 3
    assert result["shot"]["notes"] == {}
    assert result["shot"]["avg_temperature_c"] is None
    assert result["shot"]["max_pressure_bar"] is None
    assert result["shot"]["avg_flow_ml_s"] is None


async def test_shot_details_legacy_index_fallback(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.legacy_history = [{"id": "7", "timestamp": 100, "duration": 25000}]
    fake_gaggimate.notes["7"] = {"rating": 5, "notes": "Sweet"}
    result = await _details(hass, shot_id=7)
    assert result["shot"]["id"] == "7"
    assert result["shot"]["duration_ms"] == 25000
    assert result["shot"]["rating"] == 5
    assert result["shot"]["notes"]["notes"] == "Sweet"
    assert result["shot"]["weight_g"] is None
    assert len(fake_gaggimate.requests_of("req:history:list")) == 1


@pytest.mark.parametrize("shot_id", [None, 42])
async def test_shot_details_not_found(
    shot_id: int | None, hass: HomeAssistant, fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(
        [] if shot_id is None else [build_entry(1, 100), build_entry(42, 200, flags=FLAG_DELETED)]
    )
    with pytest.raises(HomeAssistantError, match="(?i)(no shots|not found)"):
        await _details(hass, **({} if shot_id is None else {"shot_id": shot_id}))
    assert fake_gaggimate.requests_of("req:history:notes:get") == []


@pytest.mark.parametrize("failure", ["index", "notes", "disconnected"])
async def test_shot_details_read_failures_propagate(
    failure: str, hass: HomeAssistant, fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    coordinator = await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100)])
    if failure == "index":
        fake_gaggimate.index_status = 503
    elif failure == "notes":
        fake_gaggimate.notes_errors["1"] = "Notes unavailable"
    else:
        await coordinator.async_shutdown()
    with pytest.raises(HomeAssistantError):
        await _details(hass, shot_id=1)


async def test_shot_services_device_selection_and_lifecycle(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry,
    fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100)])
    registry = dr.async_get(hass)
    device = dr.async_entries_for_config_entry(registry, mock_config_entry.entry_id)[0]
    assert (await _details(hass, device_id=device.id))["shot"]["id"] == 1
    with pytest.raises(HomeAssistantError, match="Select exactly one"):
        await _details(hass, device_id="unknown")
    with pytest.raises(HomeAssistantError, match="Select exactly one"):
        await _set_notes(hass, 1, rating=4, device_id="unknown")

    second = FakeGaggiMate()
    await second.start()
    entry2 = MockConfigEntry(
        domain=DOMAIN, title="Second", unique_id="second",
        data={CONF_HOST: second.host, CONF_PORT: second.port},
    )
    try:
        entry2.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry2.entry_id)
        await wait_until(lambda: hass.data[DOMAIN][entry2.entry_id].available)
        second.index_bin = build_index([build_entry(2, 200)])
        device2 = registry.async_get_or_create(
            config_entry_id=entry2.entry_id, identifiers={(DOMAIN, "second")}
        )
        with pytest.raises(HomeAssistantError, match="Select exactly one"):
            await _details(hass)
        with pytest.raises(HomeAssistantError, match="Select exactly one"):
            await _set_notes(hass, 2, notes="Ambiguous device")
        assert (await _details(hass, device_id=device2.id))["shot"]["id"] == 2
        await _set_notes(hass, 2, taste="sour", notes="Second machine", device_id=device2.id)
        assert second.notes["2"]["balanceTaste"] == "sour"
        assert second.notes["2"]["notes"] == "Second machine"
        assert fake_gaggimate.requests_of("req:history:notes:save") == []
        await hass.config_entries.async_unload(mock_config_entry.entry_id)
        assert hass.services.has_service(DOMAIN, "get_shot_details")
        assert hass.services.has_service(DOMAIN, "set_shot_notes")
        # The global service must not retain the first entry's coordinator.
        assert (await _details(hass))["shot"]["id"] == 2
        await _set_notes(hass, 2, taste="balanced", rating=5)
        assert second.notes["2"]["balanceTaste"] == "balanced"
        assert second.notes["2"]["rating"] == 5
    finally:
        await hass.config_entries.async_unload(entry2.entry_id)
        await second.stop()
    assert not hass.services.has_service(DOMAIN, "get_shot_details")
    assert not hass.services.has_service(DOMAIN, "set_shot_notes")


@pytest.mark.parametrize("taste", ["bitter", "balanced", "sour"])
async def test_set_shot_notes_preserves_current_annotations(
    taste: str, hass: HomeAssistant, fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(7, 100), build_entry(8, 200)])
    await _details(hass, shot_id=7)
    # Changes made after the prompt was sent must also survive the taste update.
    original = {
        "id": "7", "rating": 4, "beanType": "Blend", "grindSetting": "12",
        "doseIn": "18", "doseOut": "36", "ratio": "2.0", "balanceTaste": "sour",
        "notes": "Keep these notes", "futureField": {"value": True},
    }
    fake_gaggimate.notes["7"] = original.copy()
    await _set_notes(hass, 7, taste=taste)
    expected = {**original, "balanceTaste": taste}
    assert fake_gaggimate.notes["7"] == expected
    request = fake_gaggimate.requests_of("req:history:notes:save")[-1]
    assert request["id"] == "7"
    assert request["notes"] == expected
    assert "8" not in fake_gaggimate.notes
    assert (await _details(hass, shot_id=7))["shot"]["notes"]["balanceTaste"] == taste


async def test_set_shot_notes_preserves_index_rating_when_notes_empty(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100, rating=4)])
    await _set_notes(hass, 1, taste="balanced")
    assert fake_gaggimate.notes["1"] == {"balanceTaste": "balanced", "rating": 4}


@pytest.mark.parametrize("failure", ["index", "missing", "notes", "save", "discarded"])
async def test_set_shot_notes_failures_are_reported(
    failure: str, hass: HomeAssistant, fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100)])
    fake_gaggimate.notes["1"] = {"notes": "Keep me", "rating": 3}
    if failure == "index":
        fake_gaggimate.index_status = 503
    elif failure == "missing":
        fake_gaggimate.index_bin = build_index([build_entry(1, 100, flags=FLAG_DELETED)])
    elif failure == "notes":
        fake_gaggimate.notes_errors["1"] = "Read failed"
    elif failure == "save":
        fake_gaggimate.notes_save_errors["1"] = "Write failed"
    else:
        fake_gaggimate.notes_save_discard = True
    with pytest.raises(HomeAssistantError):
        await _set_notes(hass, 1, taste="bitter")
    assert fake_gaggimate.notes["1"] == {"notes": "Keep me", "rating": 3}
    assert len(fake_gaggimate.requests_of("req:history:notes:save")) == (
        1 if failure in ("save", "discarded") else 0
    )


async def test_set_shot_notes_refuses_missing_notes_response(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    coordinator = await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100)])
    with patch.object(coordinator, "_request", new=AsyncMock(return_value={})) as request:
        with pytest.raises(HomeAssistantError, match="Missing notes"):
            await _set_notes(hass, 1, taste="bitter")
    assert request.call_count == 1
    assert request.call_args.args[0]["tp"] == "req:history:notes:get"


async def test_set_shot_notes_all_attributes(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100)])
    await _set_notes(
        hass, 1, rating=5, bean_type="Blend", dose_in=18, dose_out="36",
        ratio="2.1", grind_setting="2.5", taste="balanced", notes="x" * 200,
    )
    expected = {
        "rating": 5, "beanType": "Blend", "doseIn": "18.0", "doseOut": "36.0",
        "ratio": "2.1", "grindSetting": "2.5", "balanceTaste": "balanced", "notes": "x" * 200,
    }
    assert fake_gaggimate.notes["1"] == expected
    assert (await _details(hass, shot_id=1))["shot"]["notes"] == expected


async def test_set_shot_notes_partial_updates_and_clearing(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100, rating=4)])
    original = {
        "rating": 4, "beanType": "Blend", "doseIn": "18", "doseOut": "36",
        "ratio": "2.10", "grindSetting": "12", "balanceTaste": "sour",
        "notes": "Old notes", "futureField": {"keep": True},
    }
    fake_gaggimate.notes["1"] = original.copy()
    await _set_notes(hass, 1, notes="Replacement, not appended")
    assert fake_gaggimate.notes["1"] == {**original, "notes": "Replacement, not appended"}
    await _set_notes(
        hass, 1, rating=0, bean_type="", dose_in="", dose_out="", ratio="", grind_setting="", notes=""
    )
    assert fake_gaggimate.notes["1"] == {
        "rating": 0, "beanType": "", "doseIn": "", "doseOut": "", "ratio": "",
        "grindSetting": "", "balanceTaste": "sour", "notes": "", "futureField": {"keep": True},
    }


@pytest.mark.parametrize(
    "updates,expected",
    [
        ({"dose_in": 20}, "1.80"),
        ({"dose_out": 40}, "2.22"),
        ({"dose_in": 1, "dose_out": 2.345}, "2.35"),
        ({"dose_in": ""}, ""),
        ({"dose_in": 0}, ""),
        ({"dose_in": 20, "ratio": ""}, ""),
    ],
)
async def test_set_shot_notes_ratio_calculation(
    updates: dict, expected: str, hass: HomeAssistant, fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100)])
    fake_gaggimate.notes["1"] = {"doseIn": "18", "doseOut": "36", "ratio": "2.00"}
    await _set_notes(hass, 1, **updates)
    assert fake_gaggimate.notes["1"]["ratio"] == expected


async def test_set_shot_notes_missing_or_invalid_existing_dose(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100)])
    await _set_notes(hass, 1, dose_in=18)
    assert fake_gaggimate.notes["1"]["ratio"] == ""
    fake_gaggimate.notes["1"]["doseOut"] = "invalid"
    previous_writes = len(fake_gaggimate.requests_of("req:history:notes:save"))
    with pytest.raises(HomeAssistantError, match="Cannot calculate shot ratio"):
        await _set_notes(hass, 1, dose_in=20)
    assert len(fake_gaggimate.requests_of("req:history:notes:save")) == previous_writes
    await _set_notes(hass, 1, dose_in=20, ratio=1.8)
    assert fake_gaggimate.notes["1"]["ratio"] == "1.8"
    await _set_notes(hass, 1, dose_out=40)
    assert fake_gaggimate.notes["1"]["ratio"] == "2.00"


async def test_concurrent_shot_note_updates_preserve_each_other(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100)])
    await asyncio.gather(
        _set_notes(hass, 1, rating=4, notes="Keep this"),
        _set_notes(hass, 1, taste="sour"),
    )
    assert fake_gaggimate.notes["1"] == {"rating": 4, "notes": "Keep this", "balanceTaste": "sour"}


@pytest.mark.parametrize(
    "updates",
    [
        {}, {"rating": 6}, {"rating": 1.5}, {"rating": True}, {"dose_in": -1},
        {"dose_out": "nan"}, {"ratio": "inf"}, {"notes": "x" * 201}, {"unknown": "value"},
    ],
)
async def test_invalid_shot_note_updates_do_not_write(
    updates: dict, hass: HomeAssistant, fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    with pytest.raises(vol.Invalid):
        await _set_notes(hass, 1, **updates)
    assert fake_gaggimate.index_requests == 0
    assert fake_gaggimate.requests_of("req:history:notes:save") == []
