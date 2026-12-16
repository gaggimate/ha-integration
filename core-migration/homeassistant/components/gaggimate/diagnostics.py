"""Provide privacy-preserving diagnostics for GaggiMate."""

from homeassistant.core import HomeAssistant

from .coordinator import GaggiMateConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: GaggiMateConfigEntry
) -> dict[str, str | bool | None]:
    """Report connection and sensor capabilities without exposing device payloads."""
    coordinator = entry.runtime_data
    return {
        "connected": coordinator.last_update_success,
        "pressure_supported": coordinator.data.pressure_supported,
        "display_firmware_version": coordinator.device_metadata.display_version,
        "controller_firmware_version": coordinator.device_metadata.controller_version,
    }
