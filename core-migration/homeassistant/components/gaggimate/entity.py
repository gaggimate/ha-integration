"""Shared entity behavior for GaggiMate."""

from collections.abc import Awaitable, Iterable
from typing import override

from gaggimate_client import GaggiMateError
from yarl import URL

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import BaseCoordinatorEntity

from .const import DOMAIN
from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator


class GaggiMateEntity(BaseCoordinatorEntity[GaggiMateCoordinator]):
    """An entity associated with a GaggiMate config entry."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: GaggiMateCoordinator, key: str) -> None:
        """Initialize an entity in the original registry namespace."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.registry_id}_{key}"
        data = coordinator.config_entry.data
        self._attr_device_info = DeviceInfo(
            configuration_url=URL.build(
                scheme="http", host=data[CONF_HOST], port=data[CONF_PORT]
            ),
            identifiers={(DOMAIN, coordinator.registry_id)},
            name="GaggiMate",
            manufacturer="GaggiMate",
        )

    def sync_state(self) -> None:
        """Populate HA attributes from the current push snapshot."""
        self._attr_available = self.coordinator.last_update_success

    @override
    async def async_added_to_hass(self) -> None:
        """Catch updates between discovery and listener registration."""
        await super().async_added_to_hass()
        self.sync_state()

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Refresh attributes before publishing each push update."""
        self.sync_state()
        super()._handle_coordinator_update()

    @override
    async def async_update(self) -> None:
        """Use the latest push data; the device has no status polling API."""
        self.sync_state()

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
        for entity in pending:
            entity.sync_state()
        supported = [entity for entity in pending if entity.supported]
        if supported:
            for entity in supported:
                pending.remove(entity)
            async_add_entities(supported)

    add_entities()
    if pending:
        entry.async_on_unload(entry.runtime_data.async_add_listener(add_entities))
