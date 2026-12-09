"""Shot index parsing, shot details, and the trim_shot_history service."""
from __future__ import annotations

import asyncio
import struct
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry
import voluptuous as vol

from custom_components.gaggimate.const import DOMAIN, HISTORY_INDEX_MAX_BYTES
from custom_components.gaggimate.history import (
    ShotIndexError,
    async_trim_shot_history,
    parse_shot_index,
)

from .conftest import SetupIntegration, wait_until
from .fake_server import FakeGaggiMate
from .index_bin import FLAG_COMPLETED, FLAG_DELETED, FLAG_HAS_NOTES, build_entry, build_index


def _entries(n: int, **kw):
    """n entries with ids 1..n, ascending timestamps."""
    return [build_entry(i, 1000 + i, **kw) for i in range(1, n + 1)]


def _deleted_ids(server: FakeGaggiMate) -> list[str]:
    return [r["id"] for r in server.requests_of("req:history:delete")]


async def _trim(hass: HomeAssistant, max_shots: int, keep_annotated: bool | None = None) -> None:
    data: dict = {"max_shots": max_shots}
    if keep_annotated is not None:
        data["keep_annotated"] = keep_annotated
    await hass.services.async_call(DOMAIN, "trim_shot_history", data, blocking=True)


# -- parse_shot_index -------------------------------------------------------------------


def test_parse_empty() -> None:
    assert parse_shot_index(build_index([])) == []


def test_parse_basic_fields() -> None:
    out = parse_shot_index(build_index([build_entry(5, 777, duration=1234, rating=4, flags=FLAG_COMPLETED)]))
    assert len(out) == 1
    e = out[0]
    assert (e["id"], e["timestamp"], e["duration"], e["rating"], e["flags"]) == (5, 777, 1234, 4, FLAG_COMPLETED)
    assert e["maybe_annotated"] is True


def test_parse_skips_deleted_flag() -> None:
    data = build_index(
        [build_entry(1, 10), build_entry(2, 20, flags=FLAG_COMPLETED | FLAG_DELETED), build_entry(3, 30)]
    )
    assert [e["id"] for e in parse_shot_index(data)] == [1, 3]


def test_parse_deleted_marker_removes_earlier_duplicate() -> None:
    data = build_index([build_entry(1, 10), build_entry(1, 10, flags=FLAG_DELETED)])
    assert parse_shot_index(data) == []


def test_parse_duplicate_ids_latest_wins() -> None:
    data = build_index([build_entry(1, 10, duration=1), build_entry(2, 20), build_entry(1, 10, duration=99)])
    out = parse_shot_index(data)
    assert sorted(e["id"] for e in out) == [1, 2]
    assert next(e for e in out if e["id"] == 1)["duration"] == 99


def test_parse_maybe_annotated_informational() -> None:
    out = parse_shot_index(
        build_index(
            [
                build_entry(1, 10, flags=0),
                build_entry(2, 20, flags=FLAG_HAS_NOTES),
                build_entry(3, 30, flags=0, rating=3),
            ]
        )
    )
    assert [e["maybe_annotated"] for e in out] == [False, True, True]


def test_parse_trailing_data_tolerated() -> None:
    assert len(parse_shot_index(build_index(_entries(2)) + b"\x00" * 10)) == 2


@pytest.mark.parametrize(
    "data,match",
    [
        (b"", "too small"),
        (b"\x00" * 31, "too small"),
        (b"\x00" * 160, "magic"),
    ],
)
def test_parse_corrupt_basic(data: bytes, match: str) -> None:
    with pytest.raises(ShotIndexError, match=match):
        parse_shot_index(data)


def test_parse_wrong_version() -> None:
    data = build_index(_entries(1), version=2)
    with pytest.raises(ShotIndexError, match="version"):
        parse_shot_index(data)


def test_parse_wrong_entry_size() -> None:
    data = bytearray(build_index(_entries(1)))
    struct.pack_into("<H", data, 6, 64)
    payload = bytes(data)
    with pytest.raises(ShotIndexError, match="entry size"):
        parse_shot_index(payload)


def test_parse_truncated() -> None:
    data = build_index(_entries(3))[:-1]
    with pytest.raises(ShotIndexError, match="truncated"):
        parse_shot_index(data)


def test_parse_count_larger_than_data() -> None:
    data = bytearray(build_index(_entries(2)))
    struct.pack_into("<I", data, 8, 50)
    with pytest.raises(ShotIndexError, match="truncated"):
        parse_shot_index(bytes(data))


# -- service end-to-end -----------------------------------------------------------------


async def test_empty_index(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    assert hass.services.has_service(DOMAIN, "trim_shot_history")
    fake_gaggimate.index_bin = build_index([])
    await _trim(hass, 3)
    assert fake_gaggimate.index_requests == 1
    assert _deleted_ids(fake_gaggimate) == []


async def test_single_entry_noop(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(1))
    await _trim(hass, 1)
    assert _deleted_ids(fake_gaggimate) == []


async def test_max_shots_ge_count_noop(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(5))
    await _trim(hass, 5)
    await _trim(hass, 100)
    assert _deleted_ids(fake_gaggimate) == []


async def test_deletes_oldest_with_string_ids_mixed_deleted(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    entries = [
        build_entry(1, 100),
        build_entry(2, 200, flags=FLAG_COMPLETED | FLAG_DELETED),
        build_entry(3, 300),
        build_entry(4, 400),
        build_entry(5, 500),
    ]
    fake_gaggimate.index_bin = build_index(entries)
    await _trim(hass, 2)
    ids = _deleted_ids(fake_gaggimate)
    assert ids == ["1", "3"]
    assert all(isinstance(i, str) for i in ids)
    assert fake_gaggimate.requests_of("req:history:notes:get") == []


async def test_oldest_by_timestamp_not_file_order(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 900), build_entry(2, 100), build_entry(3, 500)])
    await _trim(hass, 1)
    assert _deleted_ids(fake_gaggimate) == ["2", "3"]


async def test_keep_annotated_false_ignores_notes(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(3, rating=5, flags=FLAG_COMPLETED | FLAG_HAS_NOTES))
    fake_gaggimate.notes = {"1": {"notes": "great"}}
    await _trim(hass, 1)
    assert _deleted_ids(fake_gaggimate) == ["1", "2"]
    assert fake_gaggimate.requests_of("req:history:notes:get") == []


async def test_keep_annotated_true_checks_every_entry(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    entries = [
        build_entry(1, 100, flags=0, rating=0),  # notes only, flags unreliable -> keep
        build_entry(2, 200, flags=FLAG_HAS_NOTES),  # flag set but empty notes -> deletable
        build_entry(3, 300, flags=FLAG_COMPLETED),
        build_entry(4, 400, flags=FLAG_COMPLETED),
        build_entry(5, 500, flags=FLAG_COMPLETED),
    ]
    fake_gaggimate.index_bin = build_index(entries)
    fake_gaggimate.notes = {"1": {"notes": "sour", "rating": 0}, "2": {}}
    await _trim(hass, 2, True)
    assert sorted(r["id"] for r in fake_gaggimate.requests_of("req:history:notes:get")) == ["1", "2", "3", "4", "5"]
    # candidates (non-annotated) 2,3,4,5 -> keep newest 2 -> delete 2,3; shot 1 kept
    assert _deleted_ids(fake_gaggimate) == ["2", "3"]


async def test_keep_annotated_zero_value_fields_not_annotation(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(3))
    fake_gaggimate.notes = {"1": {"rating": 0, "notes": "", "beanType": "", "grindSetting": ""}}
    await _trim(hass, 1, True)
    assert _deleted_ids(fake_gaggimate) == ["1", "2"]


async def test_keep_annotated_flag_zero_rating_zero_notes_kept(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100, flags=0, rating=0), build_entry(2, 200)])
    fake_gaggimate.notes = {"1": {"notes": "keep me"}}
    await _trim(hass, 1, True)
    assert _deleted_ids(fake_gaggimate) == []


async def test_keep_annotated_flag_zero_notes_kept_among_many(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    entries = [build_entry(1, 100, flags=0, rating=0)] + [build_entry(i, 100 * i) for i in (2, 3, 4)]
    fake_gaggimate.index_bin = build_index(entries)
    fake_gaggimate.notes = {"1": {"notes": "keep me"}}
    await _trim(hass, 1, True)
    assert "1" not in _deleted_ids(fake_gaggimate)
    assert _deleted_ids(fake_gaggimate) == ["2", "3"]


async def test_keep_annotated_other_annotation_fields(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(4))
    fake_gaggimate.notes = {"1": {"beanType": "Ethiopia"}, "2": {"grindSetting": "12"}, "3": {"rating": 4}}
    await _trim(hass, 1, True)
    assert _deleted_ids(fake_gaggimate) == []


async def test_notes_failure_keeps_shot_and_reports(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(4))
    fake_gaggimate.notes_errors = {"1": "boom"}
    with pytest.raises(HomeAssistantError, match="could not be checked"):
        await _trim(hass, 1, True)
    # shot 1 kept; candidates 2,3,4 -> delete 2,3
    assert _deleted_ids(fake_gaggimate) == ["2", "3"]


# -- corrupt / failure modes -------------------------------------------------------------


def _corrupt_cases() -> dict[str, bytes]:
    good = build_index(_entries(5))
    wrong_size = bytearray(good)
    struct.pack_into("<H", wrong_size, 6, 100)
    big_count = bytearray(good)
    struct.pack_into("<I", big_count, 8, 999)
    bad_magic = bytearray(good)
    bad_magic[0] ^= 0xFF
    return {
        "bad_magic": bytes(bad_magic),
        "truncated": good[:-50],
        "short": good[:10],
        "wrong_version": build_index(_entries(5), version=9),
        "wrong_entry_size": bytes(wrong_size),
        "count_too_big": bytes(big_count),
    }


@pytest.mark.parametrize("case", list(_corrupt_cases()))
async def test_corrupt_index_aborts_without_delete(
    case: str, hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = _corrupt_cases()[case]
    with pytest.raises(HomeAssistantError, match="(?i)shot index"):
        await _trim(hass, 1)
    assert _deleted_ids(fake_gaggimate) == []
    assert fake_gaggimate.requests_of("req:history:list") == []


async def test_404_falls_back_to_legacy_list(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = None
    fake_gaggimate.legacy_history = [
        {"id": "20240101-0001", "timestamp": 100},
        {"id": "20240101-0002", "timestamp": 200},
        {"id": "20240101-0003", "timestamp": 300},
    ]
    await _trim(hass, 1)
    assert len(fake_gaggimate.requests_of("req:history:list")) == 1
    assert _deleted_ids(fake_gaggimate) == ["20240101-0001", "20240101-0002"]


async def test_404_legacy_without_history_key_aborts(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = None
    fake_gaggimate.legacy_history = None
    with pytest.raises(HomeAssistantError):
        await _trim(hass, 1)
    assert _deleted_ids(fake_gaggimate) == []


@pytest.mark.parametrize("status", [500, 503])
async def test_http_error_aborts_without_delete(
    status: int, hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(5))
    fake_gaggimate.index_status = status
    with pytest.raises(HomeAssistantError, match=str(status)):
        await _trim(hass, 1)
    assert _deleted_ids(fake_gaggimate) == []
    assert fake_gaggimate.requests_of("req:history:list") == []


async def test_redirect_not_followed(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(5))
    fake_gaggimate.index_redirect = True
    with pytest.raises(HomeAssistantError, match="302"):
        await _trim(hass, 1)
    assert fake_gaggimate.redirect_followed == 0
    assert _deleted_ids(fake_gaggimate) == []


async def test_oversized_body_aborts(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    good = build_index(_entries(5))
    fake_gaggimate.index_bin = good + b"\x00" * (HISTORY_INDEX_MAX_BYTES + 1)
    with pytest.raises(HomeAssistantError, match="(?i)too large"):
        await _trim(hass, 1)
    assert _deleted_ids(fake_gaggimate) == []


async def test_connection_refused_aborts(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    coordinator = await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(5))
    coordinator.port = 1  # nothing listens here
    with pytest.raises(HomeAssistantError):
        await _trim(hass, 1)
    assert _deleted_ids(fake_gaggimate) == []


async def test_per_shot_delete_error_continues_and_reports(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(5))
    fake_gaggimate.history_delete_errors = {"2": "Delete failed"}
    with pytest.raises(HomeAssistantError, match="shot 2") as exc:
        await _trim(hass, 1)
    assert "Delete failed" in str(exc.value)
    assert _deleted_ids(fake_gaggimate) == ["1", "2", "3", "4"]


# -- multiple devices / no devices ------------------------------------------------------


async def test_two_entries_one_failing_other_still_trimmed(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    second = FakeGaggiMate()
    await second.start()
    try:
        entry2 = MockConfigEntry(
            domain=DOMAIN,
            title="GaggiMate Two",
            unique_id="second",
            data={CONF_HOST: second.host, CONF_PORT: second.port},
        )
        entry2.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry2.entry_id)
        coord2 = hass.data[DOMAIN][entry2.entry_id]
        await wait_until(lambda: coord2.available)

        fake_gaggimate.index_bin = _corrupt_cases()["bad_magic"]
        second.index_bin = build_index(_entries(4))
        with pytest.raises(HomeAssistantError, match="(?i)shot index"):
            await _trim(hass, 2)
        assert _deleted_ids(fake_gaggimate) == []
        assert _deleted_ids(second) == ["1", "2"]
        await hass.config_entries.async_unload(entry2.entry_id)
        await hass.async_block_till_done()
    finally:
        await second.stop()


async def test_no_coordinators_raises() -> None:
    with pytest.raises(HomeAssistantError, match="No GaggiMate"):
        await async_trim_shot_history([], 5, False)


async def test_invalid_max_shots_rejected(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(3))
    with pytest.raises(Exception):
        await _trim(hass, 0)
    assert _deleted_ids(fake_gaggimate) == []


# -- shot details ----------------------------------------------------------------------


async def _details(hass: HomeAssistant, **data):
    return await hass.services.async_call(
        DOMAIN, "get_shot_details", data, blocking=True, return_response=True
    )


async def _set_taste(hass: HomeAssistant, shot_id: int, taste: str, **data) -> None:
    await hass.services.async_call(
        DOMAIN, "set_shot_taste", {"shot_id": shot_id, "taste": taste, **data}, blocking=True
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
    assert _deleted_ids(fake_gaggimate) == []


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


async def test_shot_details_device_selection_and_service_lifecycle(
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
        await _set_taste(hass, 1, "bitter", device_id="unknown")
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
            await _set_taste(hass, 2, "sour")
        with pytest.raises(HomeAssistantError, match="Select exactly one"):
            await _set_notes(hass, 2, notes="Ambiguous device")
        assert (await _details(hass, device_id=device2.id))["shot"]["id"] == 2
        await _set_taste(hass, 2, "sour", device_id=device2.id)
        await _set_notes(hass, 2, notes="Second machine", device_id=device2.id)
        assert second.notes["2"]["balanceTaste"] == "sour"
        assert second.notes["2"]["notes"] == "Second machine"
        assert fake_gaggimate.requests_of("req:history:notes:save") == []
        await hass.config_entries.async_unload(mock_config_entry.entry_id)
        assert hass.services.has_service(DOMAIN, "get_shot_details")
        assert hass.services.has_service(DOMAIN, "set_shot_taste")
        assert hass.services.has_service(DOMAIN, "set_shot_notes")
        # The global service must not retain the first entry's coordinator.
        assert (await _details(hass))["shot"]["id"] == 2
        await _set_taste(hass, 2, "balanced")
        await _set_notes(hass, 2, rating=5)
        assert second.notes["2"]["balanceTaste"] == "balanced"
        assert second.notes["2"]["rating"] == 5
    finally:
        await hass.config_entries.async_unload(entry2.entry_id)
        await second.stop()
    assert not hass.services.has_service(DOMAIN, "get_shot_details")
    assert not hass.services.has_service(DOMAIN, "set_shot_taste")
    assert not hass.services.has_service(DOMAIN, "set_shot_notes")


@pytest.mark.parametrize("taste", ["bitter", "balanced", "sour"])
async def test_set_shot_taste_preserves_current_annotations(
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
    await _set_taste(hass, 7, taste)
    expected = {**original, "balanceTaste": taste}
    assert fake_gaggimate.notes["7"] == expected
    request = fake_gaggimate.requests_of("req:history:notes:save")[-1]
    assert request["id"] == "7"
    assert request["notes"] == expected
    assert "8" not in fake_gaggimate.notes
    assert (await _details(hass, shot_id=7))["shot"]["notes"]["balanceTaste"] == taste


async def test_set_shot_taste_preserves_index_rating_when_notes_empty(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100, rating=4)])
    await _set_taste(hass, 1, "balanced")
    assert fake_gaggimate.notes["1"] == {"balanceTaste": "balanced", "rating": 4}


@pytest.mark.parametrize("service", ["set_shot_taste", "set_shot_notes"])
@pytest.mark.parametrize("failure", ["index", "missing", "notes", "save", "discarded"])
async def test_set_shot_taste_failures_are_reported(
    service: str, failure: str, hass: HomeAssistant, fake_gaggimate: FakeGaggiMate,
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
        await hass.services.async_call(
            DOMAIN, service, {"shot_id": 1, "taste": "bitter"}, blocking=True
        )
    assert fake_gaggimate.notes["1"] == {"notes": "Keep me", "rating": 3}
    assert len(fake_gaggimate.requests_of("req:history:notes:save")) == (
        1 if failure in ("save", "discarded") else 0
    )


async def test_set_shot_taste_refuses_missing_notes_response(
    hass: HomeAssistant, fake_gaggimate: FakeGaggiMate, setup_integration: SetupIntegration
) -> None:
    coordinator = await setup_integration()
    fake_gaggimate.index_bin = build_index([build_entry(1, 100)])
    with patch.object(coordinator, "_request", new=AsyncMock(return_value={})) as request:
        with pytest.raises(HomeAssistantError, match="Missing notes"):
            await _set_taste(hass, 1, "bitter")
    assert request.call_count == 1
    assert request.call_args.args[0]["tp"] == "req:history:notes:get"


@pytest.mark.parametrize("taste", ["bitter", "balanced", "sour"])
async def test_trim_preserves_taste_only_annotations(
    taste: str, hass: HomeAssistant, fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(3))
    fake_gaggimate.notes["1"] = {"balanceTaste": taste}
    await _trim(hass, 1, True)
    assert _deleted_ids(fake_gaggimate) == ["2"]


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
        _set_taste(hass, 1, "sour"),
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


@pytest.mark.parametrize("field", ["doseIn", "doseOut", "ratio"])
async def test_trim_preserves_dose_and_ratio_annotations(
    field: str, hass: HomeAssistant, fake_gaggimate: FakeGaggiMate,
    setup_integration: SetupIntegration,
) -> None:
    await setup_integration()
    fake_gaggimate.index_bin = build_index(_entries(3))
    fake_gaggimate.notes["1"] = {field: "2"}
    await _trim(hass, 1, True)
    assert _deleted_ids(fake_gaggimate) == ["2"]
