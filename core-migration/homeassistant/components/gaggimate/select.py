"""Mode, profile and firmware channel selection for GaggiMate."""

from typing import Literal, override

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator
from .entity import GaggiMateEntity, async_add_supported

PARALLEL_UPDATES = 0

_MODES = {"standby": 0, "brew": 1, "steam": 2, "hot_water": 3, "grind": 4}
_SINGLE_BOILER_MODES = {"steam", "hot_water"}
_UPDATE_CHANNELS: dict[str, Literal["latest", "nightly"]] = {
    "latest": "latest",
    "nightly": "nightly",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GaggiMateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up supported GaggiMate selects."""
    coordinator = entry.runtime_data
    async_add_supported(
        entry,
        async_add_entities,
        [
            GaggiMateModeSelect(coordinator),
            GaggiMateProfileSelect(coordinator),
            GaggiMateUpdateChannelSelect(coordinator),
        ],
    )


class GaggiMateModeSelect(GaggiMateEntity, SelectEntity):
    """Select the operating mode."""

    _attr_translation_key = "mode_select"

    def __init__(self, coordinator: GaggiMateCoordinator) -> None:
        """Initialize the mode select."""
        super().__init__(coordinator, "mode_select")

    @override
    def sync_state(self) -> None:
        """Apply the latest coordinator snapshot to the entity."""
        super().sync_state()
        self._attr_options = [
            option
            for option in _MODES
            if self.coordinator.state.dual_boiler is not True
            or option not in _SINGLE_BOILER_MODES
        ]
        mode = self.coordinator.state.mode
        self._attr_current_option = next(
            (option for option in self._attr_options if _MODES[option] == mode), None
        )

    @override
    async def async_select_option(self, option: str) -> None:
        """Set the operating mode."""
        await self.async_command(self.coordinator.client.set_mode(_MODES[option]))


class GaggiMateProfileSelect(GaggiMateEntity, SelectEntity):
    """Select a device-provided brew profile by label."""

    _attr_translation_key = "profile_select"

    def __init__(self, coordinator: GaggiMateCoordinator) -> None:
        """Initialize the profile select."""
        super().__init__(coordinator, "profile_select")

    @override
    def sync_state(self) -> None:
        """Apply the latest coordinator snapshot to the entity."""
        super().sync_state()
        profiles = self.coordinator.snapshot.profiles
        self._attr_options = list(profiles)
        selected = self.coordinator.state.selected_profile_id
        self._attr_current_option = next(
            (label for label, profile_id in profiles.items() if profile_id == selected),
            None,
        )

    @override
    async def async_select_option(self, option: str) -> None:
        """Select the device profile corresponding to the label."""
        await self.async_command(
            self.coordinator.client.select_profile(
                self.coordinator.snapshot.profiles[option]
            )
        )


class GaggiMateUpdateChannelSelect(GaggiMateEntity, SelectEntity):
    """Select the firmware update channel."""

    _attr_translation_key = "update_channel"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(_UPDATE_CHANNELS)

    def __init__(self, coordinator: GaggiMateCoordinator) -> None:
        """Initialize the update channel select."""
        super().__init__(coordinator, "update_channel")

    @property
    @override
    def supported(self) -> bool:
        """Return whether the firmware reports a channel."""
        return self.current_option is not None

    @override
    def sync_state(self) -> None:
        """Apply the latest coordinator snapshot to the entity."""
        super().sync_state()
        firmware = self.coordinator.snapshot.firmware
        channel = firmware.update_channel
        self._attr_current_option = channel if channel in self.options else None
        self._attr_available = self._attr_available and not firmware.updating

    @override
    async def async_select_option(self, option: str) -> None:
        """Set the update channel and check for updates."""
        await self.async_command(
            self.coordinator.client.set_update_channel(_UPDATE_CHANNELS[option])
        )
