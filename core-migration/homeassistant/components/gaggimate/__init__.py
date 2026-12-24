"""Expose local GaggiMate telemetry in Home Assistant."""

from ipaddress import IPv6Address

from gaggimate_client import GaggiMateError

from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.typing import ConfigType

from .client import create_client
from .const import CONF_LEGACY_HOST, DEFAULT_PORT, DOMAIN
from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator
from .issues import async_set_issue
from .services import async_setup_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS = (
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register integration-wide actions."""
    async_setup_services(hass)
    return True


def _uses_legacy_ids(
    hass: HomeAssistant, entry: GaggiMateConfigEntry, host: str
) -> bool:
    """Identify the original namespace and reject conflicting registry evidence."""
    # HACS used the literal host, even when Zeroconf set a different unique ID.
    # The first Core prototype instead used entry_id and no unique ID.
    prefixes = {
        value
        for device in dr.async_entries_for_config_entry(
            dr.async_get(hass), entry.entry_id
        )
        for domain, value in device.identifiers
        if domain == DOMAIN
    }
    for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        if entity.platform != DOMAIN:
            continue
        if entity.unique_id.startswith(f"{host}_"):
            prefixes.add(host)
        elif entity.unique_id.startswith(f"{entry.entry_id}_"):
            prefixes.add(entry.entry_id)
        else:
            raise ConfigEntryError(
                translation_domain=DOMAIN, translation_key="migration_failed"
            )
    if len(prefixes) > 1 or prefixes - {host, entry.entry_id}:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="migration_failed"
        )

    return host in prefixes or (not prefixes and entry.unique_id is not None)


def _check_legacy_host(
    hass: HomeAssistant, entry: GaggiMateConfigEntry, host: str
) -> None:
    # HACS omitted the port from entity IDs. Never claim another entry's IDs.
    for other in hass.config_entries.async_entries(DOMAIN, include_ignore=False):
        if other.entry_id == entry.entry_id:
            continue
        if (
            other.data.get(CONF_LEGACY_HOST) == host
            or (other.version == 1 and other.data.get(CONF_HOST) == host)
            or other.entry_id == host
        ):
            raise ConfigEntryError(
                translation_domain=DOMAIN, translation_key="migration_failed"
            )


async def async_migrate_entry(hass: HomeAssistant, entry: GaggiMateConfigEntry) -> None:
    """Keep the registry namespace used by either version-one implementation."""
    try:
        _migrate_entry(hass, entry)
    except ConfigEntryError:
        async_set_issue(hass, entry, "migration", "migration_failed")
        raise
    async_set_issue(hass, entry, "migration", None)


def _migrate_entry(hass: HomeAssistant, entry: GaggiMateConfigEntry) -> None:
    if entry.version == 2 and entry.minor_version == 1:
        return

    host = entry.data.get(CONF_HOST)
    port = entry.data.get(CONF_PORT, DEFAULT_PORT)
    if (
        entry.version != 1
        or not isinstance(host, str)
        or not host.strip()
        or CONF_LEGACY_HOST in entry.data
        or type(port) is not int
        or not 1 <= port <= 65535
    ):
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="migration_failed"
        )

    # HACS interpolated the literal host into a URL; the client adds brackets itself.
    endpoint = host.strip()
    try:
        if endpoint.startswith("[") and endpoint.endswith("]"):
            endpoint = str(IPv6Address(endpoint[1:-1]))
        # Construction validates the endpoint without opening a connection.
        create_client(hass, endpoint, port)
    except ValueError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="migration_failed"
        ) from err

    data = {**entry.data, CONF_HOST: endpoint, CONF_PORT: port}
    if _uses_legacy_ids(hass, entry, host):
        _check_legacy_host(hass, entry, host)
        data[CONF_LEGACY_HOST] = host
    hass.config_entries.async_update_entry(entry, data=data, version=2, minor_version=1)


async def async_setup_entry(hass: HomeAssistant, entry: GaggiMateConfigEntry) -> None:
    """Connect and receive measurements before forwarding the sensor platform."""
    coordinator = GaggiMateCoordinator(
        hass, entry, create_client(hass, entry.data[CONF_HOST], entry.data[CONF_PORT])
    )
    try:
        await coordinator.async_start()
    except GaggiMateError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="cannot_connect"
        ) from err
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: GaggiMateConfigEntry) -> None:
    """Unload platforms; Home Assistant cancels the entry's connection task."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
