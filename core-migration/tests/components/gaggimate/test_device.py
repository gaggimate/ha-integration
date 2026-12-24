"""Test registration of GaggiMate firmware metadata."""

from unittest.mock import patch

from gaggimate_client import GaggiMateDeviceError
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.gaggimate.const import CONF_LEGACY_HOST, DOMAIN
from homeassistant.config_entries import (
    SOURCE_USER,
    SOURCE_ZEROCONF,
    ConfigEntryDisabler,
    ConfigEntryState,
)
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)

from .conftest import DEVICE_ID, FakeClient


@pytest.mark.parametrize(
    ("host", "port", "url"),
    [
        ("gaggimate.local", 80, "http://gaggimate.local"),
        ("2001:db8::4", 8080, "http://[2001:db8::4]:8080"),
    ],
)
async def test_device_metadata_arrives_after_setup(
    hass: HomeAssistant, mock_client: FakeClient, host: str, port: int, url: str
) -> None:
    """Update the existing device without waiting for metadata at setup."""
    mock_config_entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_HOST: host, CONF_PORT: port}
    )
    mock_config_entry.add_to_hass(hass)
    mock_client.publish(93, True)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_client.metadata_requests == 1
    registry = dr.async_get(hass)
    identifier = (DOMAIN, mock_config_entry.entry_id)
    device = registry.async_get_device_by_identifier(
        identifier, mock_config_entry.entry_id
    )
    assert device is not None
    assert device.name == "GaggiMate"
    assert device.manufacturer == "GaggiMate"
    assert device.configuration_url == url
    assert device.model is None
    assert device.sw_version is None

    mock_client.publish(
        93,
        True,
        {"hardware": "GaggiMate Pro Rev 1.0", "displayVersion": "v1.10.0"},
    )
    await hass.async_block_till_done()
    updated = registry.async_get_device_by_identifier(
        identifier, mock_config_entry.entry_id
    )
    assert updated is not None
    assert updated.id == device.id
    assert updated.model == "GaggiMate Pro Rev 1.0"
    assert updated.sw_version == "v1.10.0"

    mock_client.publish(93, True, {"displayVersion": "v1.11.0"})
    await hass.async_block_till_done()
    updated = registry.async_get_device_by_identifier(
        identifier, mock_config_entry.entry_id
    )
    assert updated is not None
    assert updated.id == device.id
    assert updated.model == "GaggiMate Pro Rev 1.0"
    assert updated.sw_version == "v1.11.0"
    assert updated.configuration_url == url


@pytest.mark.parametrize(
    ("source", "host", "unique_id"),
    [
        (SOURCE_USER, "Coffee.Local.", "Coffee.Local."),
        (SOURCE_USER, "[2001:db8::4]", "[2001:db8::4]"),
        (SOURCE_ZEROCONF, "192.0.2.4", "coffee.local"),
    ],
)
@pytest.mark.parametrize("device_id", [None, DEVICE_ID])
async def test_hacs_registry_migration(
    hass: HomeAssistant,
    mock_client: FakeClient,
    source: str,
    host: str,
    unique_id: str,
    device_id: str | None,
) -> None:
    """Keep the old device and customized entities across migration and reload."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        source=source,
        unique_id=unique_id,
        title="Kitchen",
        data={CONF_HOST: host},
        options={"keep": True},
    )
    entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, host)}, name="Coffee"
    )
    entities = er.async_get(hass)
    temperature = entities.async_get_or_create(
        Platform.SENSOR,
        DOMAIN,
        f"{host}_current_temperature",
        config_entry=entry,
        device_id=device.id,
        suggested_object_id="kitchen_coffee",
    )
    pressure = entities.async_get_or_create(
        Platform.SENSOR,
        DOMAIN,
        f"{host}_current_pressure",
        config_entry=entry,
        device_id=device.id,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    mock_client.device_id = device_id
    for setup in (hass.config_entries.async_setup, hass.config_entries.async_reload):
        mock_client.publish(
            93, True, {"hardware": "Pro", "displayUpdateAvailable": False}
        )
        with patch(
            "homeassistant.components.gaggimate.create_client", return_value=mock_client
        ) as create:
            assert await setup(entry.entry_id)
        create.assert_called_with(hass, host.strip("[]"), 80)
        await hass.async_block_till_done()
        assert entry.version == 2
        assert entry.unique_id == (device_id or unique_id)
        assert entry.title == "Kitchen"
        assert entry.options == {"keep": True}
        assert entry.data[CONF_HOST] == host.strip("[]")
        assert entry.data[CONF_LEGACY_HOST] == host
        assert entry.data[CONF_PORT] == 80
        [updated] = dr.async_entries_for_config_entry(devices, entry.entry_id)
        assert updated.id == device.id
        assert updated.model == "Pro"
        state = hass.states.get(temperature.entity_id)
        assert state is not None
        assert state.state == "93"
        saved_temperature = entities.async_get(temperature.entity_id)
        assert saved_temperature is not None
        assert saved_temperature.id == temperature.id
        saved_pressure = entities.async_get(pressure.entity_id)
        assert saved_pressure is not None
        assert saved_pressure.disabled_by is er.RegistryEntryDisabler.USER
        mock_client.publish(93, True, fields={"wl": 50, "bc": True})
        await hass.async_block_till_done()
        for platform, key in (
            (Platform.SENSOR, "water_level"),
            (Platform.SENSOR, "scale_connection_status"),
            (Platform.SENSOR, "display_software_update"),
            (Platform.SENSOR, "controller_software_update"),
            (Platform.SWITCH, "power"),
            (Platform.SELECT, "mode_select"),
            (Platform.BUTTON, "brew_start"),
            (Platform.UPDATE, "firmware_update"),
        ):
            entity_id = entities.async_get_entity_id(platform, DOMAIN, f"{host}_{key}")
            assert entity_id is not None
            entity = entities.async_get(entity_id)
            assert entity is not None
            assert entity.device_id == device.id
        for key in ("temperature_c", "pressure_bar", "tank_level", "scale_connection"):
            assert (
                entities.async_get_entity_id(Platform.SENSOR, DOMAIN, f"{host}_{key}")
                is None
            )


@pytest.mark.parametrize("host", ["[coffee.local]", "[2001:db8::4", "coffee.local/ws"])
async def test_invalid_migration_endpoint(hass: HomeAssistant, host: str) -> None:
    """Reject invalid endpoints before committing the new version or defaults."""
    entry = MockConfigEntry(
        domain=DOMAIN, version=1, unique_id=host, data={CONF_HOST: host}
    )
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.MIGRATION_ERROR
    assert entry.version == 1
    assert entry.data == {CONF_HOST: host}
    issues = ir.async_get(hass)
    issue_id = f"migration_{entry.entry_id}"
    issue = issues.async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_key == "migration_failed"
    assert issue.config_entry_id == entry.entry_id
    await hass.config_entries.async_remove(entry.entry_id)
    assert issues.async_get_issue(DOMAIN, issue_id) is None


async def test_conflicting_registries(
    hass: HomeAssistant, mock_client: FakeClient
) -> None:
    """Do not merge incompatible version-one registry namespaces."""
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="coffee.local", data={CONF_HOST: "coffee.local"}
    )
    entry.add_to_hass(hass)
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "coffee.local")},
        name="Coffee",
    )
    er.async_get(hass).async_get_or_create(
        Platform.SENSOR, DOMAIN, f"{entry.entry_id}_temperature_c", config_entry=entry
    )
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.MIGRATION_ERROR
    assert entry.version == 1
    assert mock_client.connections == 0


async def test_hacs_without_registries(
    hass: HomeAssistant, mock_client: FakeClient
) -> None:
    """Use the saved host, not the discovery name, even on an offline first setup."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        source=SOURCE_ZEROCONF,
        unique_id="coffee.local",
        data={CONF_HOST: "192.0.2.4", CONF_PORT: 8080},
    )
    entry.add_to_hass(hass)
    mock_client.updates.put_nowait(None)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert (
        ir.async_get(hass).async_get_issue(DOMAIN, f"identity_{entry.entry_id}") is None
    )
    assert entry.version == 2
    assert entry.data[CONF_PORT] == 8080
    assert entry.unique_id == "coffee.local"
    mock_client.publish(93, True)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (
        er.async_get(hass).async_get_entity_id(
            Platform.SENSOR, DOMAIN, "192.0.2.4_current_temperature"
        )
        is not None
    )


async def test_hacs_host_collision(
    hass: HomeAssistant, mock_client: FakeClient
) -> None:
    """Ports cannot distinguish legacy registry identifiers."""
    first = MockConfigEntry(
        domain=DOMAIN,
        unique_id="coffee.local",
        data={CONF_HOST: "192.0.2.4", CONF_PORT: 8080},
    )
    first.add_to_hass(hass)
    second = MockConfigEntry(
        domain=DOMAIN, unique_id="192.0.2.4", data={CONF_HOST: "192.0.2.4"}
    )
    second.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(second.entry_id)
    assert second.state is ConfigEntryState.MIGRATION_ERROR
    assert first.version == second.version == 1
    assert not mock_client.connections
    issues = ir.async_get(hass)
    issue_id = f"migration_{second.entry_id}"
    assert issues.async_get_issue(DOMAIN, issue_id) is not None
    await hass.config_entries.async_remove(first.entry_id)
    mock_client.updates.put_nowait(None)
    await hass.config_entries.async_retry_migration(second.entry_id)
    retried = hass.config_entries.async_get_known_entry(second.entry_id)
    assert retried.state is ConfigEntryState.SETUP_RETRY
    assert issues.async_get_issue(DOMAIN, issue_id) is None


@pytest.mark.parametrize("reported", [None, "54a45661-0cd8-4cef-8cca-434fbf1f0b0a"])
async def test_pinned_identity(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_client: FakeClient,
    reported: str | None,
) -> None:
    """Upgrade a prototype in place and never fall back to endpoint identity."""
    entry = mock_config_entry
    entry.add_to_hass(hass)
    mock_client.device_id = DEVICE_ID
    mock_client.publish(93, True)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.unique_id == DEVICE_ID
    assert er.async_get(hass).async_get_entity_id(
        Platform.SENSOR, DOMAIN, f"{entry.entry_id}_temperature_c"
    )
    mock_client.device_id = reported
    mock_client.publish(94, True)
    assert not await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.unique_id == DEVICE_ID
    assert not mock_client.open
    issues = ir.async_get(hass)
    issue_id = f"identity_{entry.entry_id}"
    issue = issues.async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_key == (
        "device_identity_changed" if reported else "device_identity_missing"
    )
    assert issue.translation_placeholders == {"name": entry.title}
    assert issue.severity is ir.IssueSeverity.ERROR
    assert not issue.is_fixable
    mock_client.device_id = DEVICE_ID
    mock_client.publish(93, True)
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert issues.async_get_issue(DOMAIN, issue_id) is None


async def test_duplicate_identity_on_upgrade(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    """Do not steal another entry's verified identity."""
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=DEVICE_ID,
        disabled_by=ConfigEntryDisabler.USER,
        data={CONF_HOST: "other.local"},
    ).add_to_hass(hass)
    mock_config_entry.add_to_hass(hass)
    mock_client.device_id = DEVICE_ID
    mock_client.publish(93, True)
    assert not await hass.config_entries.async_setup(mock_config_entry.entry_id)
    assert mock_config_entry.unique_id is None
    assert not mock_client.open
    issues = ir.async_get(hass)
    issue_id = f"identity_{mock_config_entry.entry_id}"
    issue = issues.async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_key == "device_identity_duplicate"
    assert issue.config_entry_id == mock_config_entry.entry_id
    await hass.config_entries.async_remove(mock_config_entry.entry_id)
    assert issues.async_get_issue(DOMAIN, issue_id) is None


async def test_explicit_identity_failure(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    """An explicit identity failure is not legacy firmware silence."""
    entry = mock_config_entry
    entry.add_to_hass(hass)
    with patch.object(
        mock_client,
        "fetch_device_id",
        side_effect=GaggiMateDeviceError("device_identity_unavailable"),
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not mock_client.open
    issues = ir.async_get(hass)
    issue_id = f"identity_{entry.entry_id}"
    issue = issues.async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_key == "device_identity_unavailable"
    mock_client.publish(93, True)
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert issues.async_get_issue(DOMAIN, issue_id) is None
