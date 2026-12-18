"""Measurements, operating state and diagnostic sensors for GaggiMate."""

from collections.abc import Mapping
from typing import override

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_LEGACY_HOST
from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator
from .entity import GaggiMateEntity, async_add_supported
from .sensor_descriptions import (
    LEGACY_SENSORS,
    SENSORS,
    GaggiMateSensorDescription,
    Value,
)

PARALLEL_UPDATES = 0

_LEGACY_KEYS = {
    "temperature_c": "current_temperature",
    "pressure_bar": "current_pressure",
    "tank_level": "water_level",
    "scale_connection": "scale_connection_status",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GaggiMateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add sensors when their measurements or capabilities become known."""
    descriptions = SENSORS
    if CONF_LEGACY_HOST in entry.data:
        descriptions += LEGACY_SENSORS
    async_add_supported(
        entry,
        async_add_entities,
        (
            GaggiMateSensor(entry.runtime_data, description)
            for description in descriptions
        ),
    )


class GaggiMateSensor(GaggiMateEntity, SensorEntity):  # pyright: ignore[reportIncompatibleVariableOverride]
    """A measurement or state from the GaggiMate status stream."""

    def __init__(
        self, coordinator: GaggiMateCoordinator, description: GaggiMateSensorDescription
    ) -> None:
        """Initialize a machine sensor."""
        key = description.key
        if CONF_LEGACY_HOST in coordinator.config_entry.data:
            key = _LEGACY_KEYS.get(key, key)
        super().__init__(coordinator, key)
        self.entity_description = self._description = description

    @property
    @override
    def supported(self) -> bool:
        """Return whether the machine exposes the reading."""
        if self._description.supported is not None:
            return self._description.supported(self.coordinator)
        return self.native_value is not None

    @property
    @override
    def native_value(self) -> Value:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return the latest reading in its native unit."""
        return self._description.read(self.coordinator)

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, object] | None:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return additional data associated with the reading."""
        if self._description.attributes is not None:
            return self._description.attributes(self.coordinator)
        return None
