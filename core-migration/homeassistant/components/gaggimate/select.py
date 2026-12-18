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


class GaggiMateModeSelect(GaggiMateEntity, SelectEntity):  # pyright: ignore[reportIncompatibleVariableOverride]
    """Select the operating mode."""

    _attr_translation_key = "mode_select"

    def __init__(self, coordinator: GaggiMateCoordinator) -> None:
        """Initialize the mode select."""
        super().__init__(coordinator, "mode_select")

    @property
    @override
    def options(self) -> list[str]:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return the modes offered by this boiler configuration."""
        if self.coordinator.state.dual_boiler is True:
            return [option for option in _MODES if option not in _SINGLE_BOILER_MODES]
        return list(_MODES)

    @property
    @override
    def current_option(self) -> str | None:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return the reported mode if it is selectable."""
        mode = self.coordinator.state.mode
        return next((option for option in self.options if _MODES[option] == mode), None)

    @override
    async def async_select_option(self, option: str) -> None:
        """Set the operating mode."""
        await self.async_command(self.coordinator.client.set_mode(_MODES[option]))


class GaggiMateProfileSelect(GaggiMateEntity, SelectEntity):  # pyright: ignore[reportIncompatibleVariableOverride]
    """Select a device-provided brew profile by label."""

    _attr_translation_key = "profile_select"

    def __init__(self, coordinator: GaggiMateCoordinator) -> None:
        """Initialize the profile select."""
        super().__init__(coordinator, "profile_select")

    @property
    @override
    def options(self) -> list[str]:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return the device's profile labels."""
        return list(self.coordinator.snapshot.profiles)

    @property
    @override
    def current_option(self) -> str | None:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Look up the selected profile's label by its ID."""
        selected = self.coordinator.state.selected_profile_id
        return next(
            (
                label
                for label, profile_id in self.coordinator.snapshot.profiles.items()
                if profile_id == selected
            ),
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

    @property
    @override
    def available(self) -> bool:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Prevent channel changes while an update is running."""
        return super().available and not self.coordinator.snapshot.firmware.updating

    @property
    @override
    def current_option(self) -> str | None:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return the reported update channel."""
        channel = self.coordinator.snapshot.firmware.update_channel
        return channel if channel in self.options else None

    @override
    async def async_select_option(self, option: str) -> None:
        """Set the update channel and check for updates."""
        await self.async_command(
            self.coordinator.client.set_update_channel(_UPDATE_CHANNELS[option])
        )
