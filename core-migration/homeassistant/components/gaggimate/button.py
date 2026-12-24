"""Button controls for GaggiMate."""

from collections.abc import Awaitable, Callable
from typing import override

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator
from .entity import GaggiMateEntity, async_add_supported

PARALLEL_UPDATES = 0


class GaggiMateButtonDescription(ButtonEntityDescription, frozen_or_thawed=True):
    """Describe a GaggiMate button command and its gates."""

    press_fn: Callable[[GaggiMateCoordinator], Awaitable[None]]
    supported_fn: Callable[[GaggiMateCoordinator], bool] = lambda _: True
    available_fn: Callable[[GaggiMateCoordinator], bool] = lambda _: True


def _brew_confirmation_pending(coordinator: GaggiMateCoordinator) -> bool:
    """Return whether the firmware is waiting for a brew confirmation."""
    return coordinator.snapshot.brew_confirmation is not None


_BUTTONS: tuple[GaggiMateButtonDescription, ...] = (
    GaggiMateButtonDescription(
        key="brew_start",
        translation_key="brew_start",
        press_fn=lambda coordinator: coordinator.client.start_brew(),
    ),
    GaggiMateButtonDescription(
        key="brew_stop",
        translation_key="brew_stop",
        press_fn=lambda coordinator: coordinator.client.stop_brew(),
    ),
    GaggiMateButtonDescription(
        key="flush",
        translation_key="flush",
        press_fn=lambda coordinator: coordinator.client.start_flush(),
    ),
    GaggiMateButtonDescription(
        key="flush_stop",
        translation_key="flush_stop",
        press_fn=lambda coordinator: coordinator.client.stop_flush(),
    ),
    GaggiMateButtonDescription(
        key="process_clear",
        translation_key="process_clear",
        press_fn=lambda coordinator: coordinator.client.clear_process(),
    ),
    GaggiMateButtonDescription(
        key="tare_scale",
        translation_key="tare_scale",
        press_fn=lambda coordinator: coordinator.client.tare_scale(),
        supported_fn=lambda coordinator: coordinator.state.hardware_scale is True,
    ),
    GaggiMateButtonDescription(
        key="brew_confirm",
        translation_key="brew_confirm",
        press_fn=lambda coordinator: coordinator.client.start_brew(
            ignore_warnings=True
        ),
        available_fn=_brew_confirmation_pending,
    ),
    GaggiMateButtonDescription(
        key="brew_confirm_cancel",
        translation_key="brew_confirm_cancel",
        press_fn=lambda coordinator: coordinator.client.cancel_brew_confirmation(),
        available_fn=_brew_confirmation_pending,
    ),
    GaggiMateButtonDescription(
        key="backflush_start",
        translation_key="backflush_start",
        press_fn=lambda coordinator: coordinator.client.start_cleaning("backflush"),
        supported_fn=lambda coordinator: any(
            warning.key == "backflush" for warning in coordinator.state.warnings
        ),
        entity_registry_enabled_default=False,
    ),
    GaggiMateButtonDescription(
        key="backflush_complete",
        translation_key="backflush_complete",
        press_fn=lambda coordinator: coordinator.client.complete_cleaning("backflush"),
        supported_fn=lambda coordinator: any(
            warning.key == "backflush" for warning in coordinator.state.warnings
        ),
    ),
    GaggiMateButtonDescription(
        key="descaling_start",
        translation_key="descaling_start",
        press_fn=lambda coordinator: coordinator.client.start_cleaning("descaling"),
        supported_fn=lambda coordinator: any(
            warning.key == "descaling" for warning in coordinator.state.warnings
        ),
        entity_registry_enabled_default=False,
    ),
    GaggiMateButtonDescription(
        key="descaling_complete",
        translation_key="descaling_complete",
        press_fn=lambda coordinator: coordinator.client.complete_cleaning("descaling"),
        supported_fn=lambda coordinator: any(
            warning.key == "descaling" for warning in coordinator.state.warnings
        ),
    ),
    GaggiMateButtonDescription(
        key="check_for_updates",
        translation_key="check_for_updates",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda coordinator: coordinator.client.check_for_updates(),
        supported_fn=lambda coordinator: (
            coordinator.snapshot.firmware.update_channel is not None
        ),
        available_fn=lambda coordinator: not coordinator.snapshot.firmware.updating,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GaggiMateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up supported GaggiMate buttons."""
    async_add_supported(
        entry,
        async_add_entities,
        [GaggiMateButton(entry.runtime_data, description) for description in _BUTTONS],
    )


class GaggiMateButton(GaggiMateEntity, ButtonEntity):
    """A button backed by a GaggiMate client command."""

    def __init__(
        self, coordinator: GaggiMateCoordinator, description: GaggiMateButtonDescription
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, description.key)
        self.entity_description = self._description = description

    @property
    @override
    def supported(self) -> bool:
        """Return whether the machine supports this command."""
        return self._description.supported_fn(self.coordinator)

    @override
    def sync_state(self) -> None:
        """Apply the latest coordinator snapshot to the entity."""
        super().sync_state()
        self._attr_available = (
            self._attr_available
            and self.supported
            and self._description.available_fn(self.coordinator)
        )

    @override
    async def async_press(self) -> None:
        """Run the button command."""
        await self.async_command(self._description.press_fn(self.coordinator))
