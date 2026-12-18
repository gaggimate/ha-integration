"""Binary machine status and warnings for GaggiMate."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator
from .entity import GaggiMateEntity, async_add_supported

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class GaggiMateBinaryDescription(BinarySensorEntityDescription):
    """Describe a binary status and optional device capability."""

    read: Callable[[GaggiMateCoordinator], bool | None]
    supported: Callable[[GaggiMateCoordinator], bool] | None = None


_BINARY_SENSORS = (
    GaggiMateBinaryDescription(
        key="brew_confirm_pending",
        translation_key="brew_confirm_pending",
        read=lambda c: c.snapshot.brew_confirmation is not None,
    ),
    GaggiMateBinaryDescription(
        key="controller_error",
        translation_key="controller_error",
        read=lambda c: c.state.controller_error,
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    GaggiMateBinaryDescription(
        key="update_available",
        translation_key="update_available",
        read=lambda c: c.state.update_available,
        device_class=BinarySensorDeviceClass.UPDATE,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    GaggiMateBinaryDescription(
        key="tank_level_low",
        translation_key="tank_level_low",
        read=lambda c: c.state.tank_low,
        device_class=BinarySensorDeviceClass.PROBLEM,
        supported=lambda c: c.state.tank_level_supported is True,
    ),
    GaggiMateBinaryDescription(
        key="steam_boiler_low",
        translation_key="steam_boiler_low",
        read=lambda c: c.state.steam_boiler_low,
        device_class=BinarySensorDeviceClass.PROBLEM,
        supported=lambda c: c.state.steam_level_supported is True,
    ),
    GaggiMateBinaryDescription(
        key="display_update_available",
        translation_key="display_update_available",
        read=lambda c: c.snapshot.firmware.display_update_available,
        device_class=BinarySensorDeviceClass.UPDATE,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    GaggiMateBinaryDescription(
        key="controller_update_available",
        translation_key="controller_update_available",
        read=lambda c: c.snapshot.firmware.controller_update_available,
        device_class=BinarySensorDeviceClass.UPDATE,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GaggiMateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up supported binary sensors."""
    async_add_supported(
        entry,
        async_add_entities,
        (
            GaggiMateBinarySensor(entry.runtime_data, description)
            for description in _BINARY_SENSORS
        ),
    )


class GaggiMateBinarySensor(GaggiMateEntity, BinarySensorEntity):  # pyright: ignore[reportIncompatibleVariableOverride]
    """A binary condition reported by GaggiMate."""

    def __init__(
        self, coordinator: GaggiMateCoordinator, description: GaggiMateBinaryDescription
    ) -> None:
        """Initialize a binary sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = self._description = description

    @property
    @override
    def supported(self) -> bool:
        """Return whether the condition is supported."""
        if self._description.supported is not None:
            return self._description.supported(self.coordinator)
        return self.is_on is not None

    @property
    @override
    def is_on(self) -> bool | None:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return whether the condition holds."""
        return self._description.read(self.coordinator)

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, object] | None:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return the warnings that blocked the current brew start."""
        if self._description.key != "brew_confirm_pending":
            return None
        return {
            "warnings": [
                {"key": warning.key, "severity_level": warning.level}
                for warning in self.coordinator.snapshot.pending_brew_warnings
            ]
        }
