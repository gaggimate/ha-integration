"""Shared entity behavior for GaggiMate."""

from collections.abc import Awaitable, Iterable

from gaggimate_client import GaggiMateError

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator


class GaggiMateEntity(CoordinatorEntity[GaggiMateCoordinator]):
    """An entity associated with a GaggiMate config entry."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: GaggiMateCoordinator, key: str) -> None:
        """Initialize an entity using the prototype's entry-based identifier."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)}, name="GaggiMate", manufacturer="GaggiMate"
        )

    @property
    def supported(self) -> bool:
        """Return whether the machine supports this entity."""
        return True

    async def async_command(self, command: Awaitable[None]) -> None:
        """Translate device command failures for Home Assistant."""
        try:
            await command
        except GaggiMateError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="command_failed"
            ) from err


@callback
def async_add_supported(
    entry: GaggiMateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    entities: Iterable[GaggiMateEntity],
) -> None:
    """Add entities when their capabilities first become known."""
    pending = list(entities)

    @callback
    def add_entities() -> None:
        supported = [entity for entity in pending if entity.supported]
        if supported:
            for entity in supported:
                pending.remove(entity)
            async_add_entities(supported)

    add_entities()
    if pending:
        entry.async_on_unload(entry.runtime_data.async_add_listener(add_entities))
