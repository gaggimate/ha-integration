"""The GaggiMate integration."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_DEVICE_ID, CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.exceptions import ConfigEntryNotReady, ServiceValidationError

from .const import (
    ATTR_MAX_SHOTS,
    ATTR_KEEP_ANNOTATED,
    ATTR_SHOT_ID,
    ATTR_TASTE,
    DATA_SERVICES,
    DEFAULT_PORT,
    DOMAIN,
    SERVICE_GET_SHOT_DETAILS,
    SERVICE_SET_SHOT_TASTE,
    SERVICE_TRIM_SHOT_HISTORY,
)
from .coordinator import GaggiMateCoordinator
from .history import async_get_shot_details, async_set_shot_taste, async_trim_shot_history

_LOGGER = logging.getLogger(__name__)

SERVICE_TRIM_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_MAX_SHOTS): cv.positive_int,
        vol.Optional(ATTR_KEEP_ANNOTATED, default=False): cv.boolean,
    }
)

SERVICE_GET_SHOT_DETAILS_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_DEVICE_ID): cv.string,
        vol.Optional(ATTR_SHOT_ID): vol.All(vol.Coerce(int), vol.Range(min=1, max=0xFFFFFFFF)),
    }
)

SERVICE_SET_SHOT_TASTE_SCHEMA = SERVICE_GET_SHOT_DETAILS_SCHEMA.extend(
    {
        vol.Required(ATTR_SHOT_ID): vol.All(vol.Coerce(int), vol.Range(min=1, max=0xFFFFFFFF)),
        vol.Required(ATTR_TASTE): vol.In(("bitter", "balanced", "sour")),
    }
)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.SELECT,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.EVENT,
    Platform.UPDATE,
]


def _get_coordinator(hass: HomeAssistant, device_id: str | None) -> GaggiMateCoordinator:
    """Resolve exactly one loaded device for shot actions."""
    coordinators: dict[str, GaggiMateCoordinator] = hass.data.get(DOMAIN, {})
    if device_id is not None:
        registry = dr.async_get(hass)
        matches = [
            coordinator
            for entry_id, coordinator in coordinators.items()
            if any(
                device.id == device_id
                for device in dr.async_entries_for_config_entry(registry, entry_id)
            )
        ]
    else:
        matches = list(coordinators.values())
    if len(matches) != 1:
        raise ServiceValidationError("Select exactly one loaded GaggiMate device using device_id")
    return matches[0]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up GaggiMate from a config entry."""
    host = entry.data[CONF_HOST]
    port = entry.data.get(CONF_PORT, DEFAULT_PORT)

    coordinator = GaggiMateCoordinator(hass, host, port)

    try:
        await coordinator.async_start()
    except Exception as err:
        _LOGGER.error("Failed to connect to GaggiMate: %s", err)
        raise ConfigEntryNotReady from err

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _async_trim_shot_history(call: ServiceCall) -> None:
        """Trim shot history on all configured devices, keeping only newest max_shots entries each."""

        coordinators: list[GaggiMateCoordinator] = list(hass.data.get(DOMAIN, {}).values())
        await async_trim_shot_history(
            coordinators,
            call.data.get(ATTR_MAX_SHOTS),
            bool(call.data.get(ATTR_KEEP_ANNOTATED)),
        )

    async def _async_get_shot_details(call: ServiceCall) -> dict[str, Any]:
        """Return details from exactly one loaded GaggiMate device."""
        coordinator = _get_coordinator(hass, call.data.get(ATTR_DEVICE_ID))
        return {"shot": await async_get_shot_details(coordinator, call.data.get(ATTR_SHOT_ID))}

    async def _async_set_shot_taste(call: ServiceCall) -> None:
        """Save the taste selection on the requested device and shot."""
        coordinator = _get_coordinator(hass, call.data.get(ATTR_DEVICE_ID))
        await async_set_shot_taste(coordinator, call.data[ATTR_SHOT_ID], call.data[ATTR_TASTE])

    # Register the service once globally
    if DATA_SERVICES not in hass.data:
        hass.data[DATA_SERVICES] = 0

    if hass.data[DATA_SERVICES] == 0:
        hass.services.async_register(
            DOMAIN,
            SERVICE_TRIM_SHOT_HISTORY,
            _async_trim_shot_history,
            schema=SERVICE_TRIM_SCHEMA,
        )
        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_SHOT_DETAILS,
            _async_get_shot_details,
            schema=SERVICE_GET_SHOT_DETAILS_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )
        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_SHOT_TASTE,
            _async_set_shot_taste,
            schema=SERVICE_SET_SHOT_TASTE_SCHEMA,
        )
    hass.data[DATA_SERVICES] += 1

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        coordinator: GaggiMateCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.async_shutdown()

        # Remove service handler when last entry is removed
        if DATA_SERVICES in hass.data:
            hass.data[DATA_SERVICES] -= 1
            if hass.data[DATA_SERVICES] <= 0:
                hass.services.async_remove(DOMAIN, SERVICE_TRIM_SHOT_HISTORY)
                hass.services.async_remove(DOMAIN, SERVICE_GET_SHOT_DETAILS)
                hass.services.async_remove(DOMAIN, SERVICE_SET_SHOT_TASTE)
                hass.data.pop(DATA_SERVICES, None)

    return unload_ok
