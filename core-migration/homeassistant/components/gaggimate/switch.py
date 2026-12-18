"""Switch controls for GaggiMate."""

from collections.abc import Awaitable, Callable
from typing import Any, override

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator
from .entity import GaggiMateEntity, async_add_supported

PARALLEL_UPDATES = 0


class GaggiMateSwitchDescription(SwitchEntityDescription, frozen_or_thawed=True):
    """Describe a state read and a switch command."""

    state_fn: Callable[[GaggiMateCoordinator], bool | None]
    set_fn: Callable[[GaggiMateCoordinator, bool], Awaitable[None]]
    supported_fn: Callable[[GaggiMateCoordinator], bool] = lambda _: True


def _machine_active(coordinator: GaggiMateCoordinator) -> bool | None:
    """Return whether the machine is out of standby."""
    mode = coordinator.state.mode
    return None if mode is None else mode != 0


_SWITCHES: tuple[GaggiMateSwitchDescription, ...] = (
    GaggiMateSwitchDescription(
        key="power",
        translation_key="power",
        state_fn=_machine_active,
        set_fn=lambda coordinator, enabled: coordinator.client.set_mode(
            1 if enabled else 0
        ),
    ),
    GaggiMateSwitchDescription(
        key="steam_heater",
        translation_key="steam_heater",
        state_fn=lambda coordinator: coordinator.state.steam_active,
        set_fn=lambda coordinator, enabled: coordinator.client.set_steam_heater(
            enabled
        ),
        supported_fn=lambda coordinator: coordinator.state.dual_boiler is True,
    ),
    GaggiMateSwitchDescription(
        key="grind",
        translation_key="grind",
        state_fn=lambda coordinator: coordinator.state.grinding,
        set_fn=lambda coordinator, enabled: coordinator.client.set_grinding(enabled),
        supported_fn=lambda coordinator: coordinator.state.grinding is not None,
    ),
    GaggiMateSwitchDescription(
        key="grind_by_weight",
        translation_key="grind_by_weight",
        state_fn=lambda coordinator: coordinator.state.grind_by_weight,
        set_fn=lambda coordinator, enabled: coordinator.client.set_grind_by_weight(
            enabled
        ),
        supported_fn=lambda coordinator: coordinator.state.volumetric_available is True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GaggiMateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up supported GaggiMate switches."""
    async_add_supported(
        entry,
        async_add_entities,
        [GaggiMateSwitch(entry.runtime_data, description) for description in _SWITCHES],
    )


class GaggiMateSwitch(GaggiMateEntity, SwitchEntity):
    """A switch backed by machine state and a client command."""

    def __init__(
        self, coordinator: GaggiMateCoordinator, description: GaggiMateSwitchDescription
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, description.key)
        self.entity_description = self._description = description

    @property
    @override
    def supported(self) -> bool:
        """Return whether the machine supports this switch."""
        return self._description.supported_fn(self.coordinator)

    @override
    def sync_state(self) -> None:
        """Apply the latest coordinator snapshot to the entity."""
        super().sync_state()
        self._attr_is_on = self._description.state_fn(self.coordinator)
        self._attr_available = (
            self._attr_available
            and self.supported
            and (self._description.key == "power" or self._attr_is_on is not None)
        )

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the switch on."""
        await self.async_command(self._description.set_fn(self.coordinator, True))

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the switch off."""
        await self.async_command(self._description.set_fn(self.coordinator, False))
