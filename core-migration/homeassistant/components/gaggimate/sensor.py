"""Measurements, operating state and diagnostic sensors for GaggiMate."""

from collections.abc import Mapping
from typing import override

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator
from .entity import GaggiMateEntity, async_add_supported
from .sensor_descriptions import SENSORS, GaggiMateSensorDescription, Value

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GaggiMateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add sensors when their measurements or capabilities become known."""
    async_add_supported(
        entry,
        async_add_entities,
        (GaggiMateSensor(entry.runtime_data, description) for description in SENSORS),
    )


class GaggiMateSensor(GaggiMateEntity, SensorEntity):  # pyright: ignore[reportIncompatibleVariableOverride]
    """A measurement or state from the GaggiMate status stream."""

    entity_description: GaggiMateSensorDescription

    def __init__(
        self, coordinator: GaggiMateCoordinator, description: GaggiMateSensorDescription
    ) -> None:
        """Initialize a machine sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    @override
    def supported(self) -> bool:
        """Return whether the machine exposes the reading."""
        if self.entity_description.supported is not None:
            return self.entity_description.supported(self.coordinator)
        return self.native_value is not None

    @property
    @override
    def native_value(self) -> Value:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return the latest reading in its native unit."""
        return self.entity_description.read(self.coordinator)

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, object] | None:
        """Return additional data associated with the reading."""
        if self.entity_description.attributes is not None:
            return self.entity_description.attributes(self.coordinator)
        return None
