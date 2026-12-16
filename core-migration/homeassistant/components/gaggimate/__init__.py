"""Expose local GaggiMate telemetry in Home Assistant."""

from gaggimate_client import GaggiMateError

from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .client import create_client
from .const import DOMAIN
from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator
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
