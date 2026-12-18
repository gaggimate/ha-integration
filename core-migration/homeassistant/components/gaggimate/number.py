"""Temperature and grind target controls for GaggiMate."""

from collections.abc import Awaitable, Callable
from typing import override

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import UnitOfMass, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator
from .entity import GaggiMateEntity, async_add_supported

PARALLEL_UPDATES = 0


class GaggiMateNumberDescription(NumberEntityDescription, frozen_or_thawed=True):
    """Describe a GaggiMate setpoint and its command."""

    value_fn: Callable[[GaggiMateCoordinator], float | None]
    set_fn: Callable[[GaggiMateCoordinator, float], Awaitable[None]]
    supported_fn: Callable[[GaggiMateCoordinator], bool] = lambda _: True
    available_fn: Callable[[GaggiMateCoordinator], bool] = lambda _: True


_NUMBERS: tuple[GaggiMateNumberDescription, ...] = (
    GaggiMateNumberDescription(
        key="target_temperature_setpoint",
        translation_key="target_temperature_setpoint",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=0,
        native_max_value=160,
        native_step=1,
        value_fn=lambda coordinator: coordinator.state.target_temperature_c,
        set_fn=lambda coordinator, value: coordinator.client.set_temperature(value),
    ),
    GaggiMateNumberDescription(
        key="grind_target_duration",
        translation_key="grind_target_duration",
        device_class=NumberDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        native_min_value=5,
        native_max_value=300,
        native_step=1,
        value_fn=lambda coordinator: coordinator.state.grind_duration_s,
        set_fn=lambda coordinator, value: coordinator.client.set_grind_target(
            "duration", value
        ),
        supported_fn=lambda coordinator: coordinator.state.grind_duration_s is not None,
        available_fn=lambda coordinator: coordinator.state.grind_by_weight is False,
    ),
    GaggiMateNumberDescription(
        key="grind_target_weight",
        translation_key="grind_target_weight",
        device_class=NumberDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.GRAMS,
        native_min_value=5,
        native_max_value=250,
        native_step=0.5,
        value_fn=lambda coordinator: coordinator.state.grind_weight_g,
        set_fn=lambda coordinator, value: coordinator.client.set_grind_target(
            "weight", value
        ),
        supported_fn=lambda coordinator: (
            coordinator.state.volumetric_available is True
            and coordinator.state.grind_weight_g is not None
        ),
        available_fn=lambda coordinator: coordinator.state.grind_by_weight is True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GaggiMateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up supported GaggiMate setpoints."""
    async_add_supported(
        entry,
        async_add_entities,
        [GaggiMateNumber(entry.runtime_data, description) for description in _NUMBERS],
    )


class GaggiMateNumber(GaggiMateEntity, NumberEntity):
    """A setpoint backed by machine state and a client command."""

    _attr_mode = NumberMode.BOX

    def __init__(
        self, coordinator: GaggiMateCoordinator, description: GaggiMateNumberDescription
    ) -> None:
        """Initialize the number."""
        super().__init__(coordinator, description.key)
        self.entity_description = self._description = description

    @property
    @override
    def supported(self) -> bool:
        """Return whether the machine supports this setpoint."""
        return self._description.supported_fn(self.coordinator)

    @property
    @override
    def available(self) -> bool:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return whether this setpoint can currently be changed."""
        return super().available and self._description.available_fn(self.coordinator)

    @property
    @override
    def native_value(self) -> float | None:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return the reported setpoint in its native unit."""
        return self._description.value_fn(self.coordinator)

    @override
    async def async_set_native_value(self, value: float) -> None:
        """Set the target in its native unit."""
        await self.async_command(self._description.set_fn(self.coordinator, value))
