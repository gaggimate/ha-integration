"""Firmware updates for GaggiMate."""

from typing import Literal, override

from homeassistant.components.update import (
    UpdateDeviceClass,
    UpdateEntity,
    UpdateEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator
from .entity import GaggiMateEntity, async_add_supported

PARALLEL_UPDATES = 0

type FirmwareComponent = Literal["display", "controller", "both"]

_DISPLAY_PHASES = (1, 2)  # Firmware and display filesystem.
_CONTROLLER_PHASE = 3
_FINISHED_PHASE = 4


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GaggiMateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up firmware update entities when OTA support becomes known."""
    coordinator = entry.runtime_data
    async_add_supported(
        entry,
        async_add_entities,
        [
            GaggiMateUpdate(coordinator, "display_firmware_update", "display"),
            GaggiMateUpdate(coordinator, "controller_firmware_update", "controller"),
            GaggiMateUpdate(coordinator, "firmware_update", "both"),
        ],
    )


class GaggiMateUpdate(GaggiMateEntity, UpdateEntity):  # pyright: ignore[reportIncompatibleVariableOverride]
    """Install the firmware offered by the device's current update channel."""

    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_supported_features = (
        UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
    )

    def __init__(
        self, coordinator: GaggiMateCoordinator, key: str, component: FirmwareComponent
    ) -> None:
        """Initialize the update entity for a firmware target."""
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._component: FirmwareComponent = component

    @property
    @override
    def supported(self) -> bool:
        """Recognize legacy telemetry, OTA settings and externally started updates."""
        firmware = self.coordinator.snapshot.firmware
        return (
            self.coordinator.state.update_available is not None
            or firmware.update_channel is not None
            or firmware.updating
            or firmware.display_update_available is not None
            or firmware.controller_update_available is not None
        )

    @property
    @override
    def installed_version(self) -> str | None:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return the installed version or version pair for this target."""
        firmware = self.coordinator.snapshot.firmware
        display = firmware.display_version
        controller = firmware.controller_version
        if self._component == "display":
            return display
        if self._component == "controller":
            return controller
        if display is None or controller is None:
            return None
        if display == controller:
            return display
        return f"Display {display}, Controller {controller}"

    @property
    @override
    def latest_version(self) -> str | None:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return the offered version, or the installed version if up to date."""
        firmware = self.coordinator.snapshot.firmware
        flags: tuple[bool | None, ...]
        if self._component == "display":
            flags = (firmware.display_update_available,)
        elif self._component == "controller":
            flags = (firmware.controller_update_available,)
        else:
            flags = (
                firmware.display_update_available,
                firmware.controller_update_available,
            )
        if True in flags:
            return firmware.latest_version
        if None not in flags:
            return self.installed_version
        return None

    @override
    def version_is_newer(self, latest_version: str, installed_version: str) -> bool:
        """Honor the channel's offered version regardless of version ordering."""
        return latest_version != installed_version

    @property
    @override
    def in_progress(self) -> bool:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return whether a device-wide firmware update is running."""
        return self.coordinator.snapshot.firmware.updating

    @property
    @override
    def update_percentage(self) -> int | None:  # pyright: ignore[reportIncompatibleVariableOverride]
        """Return the percentage for an active phase relevant to this target."""
        firmware = self.coordinator.snapshot.firmware
        if not firmware.updating:
            return None
        if (
            (firmware.phase == _FINISHED_PHASE and firmware.flashed)
            or (firmware.phase in _DISPLAY_PHASES and self._component != "controller")
            or (firmware.phase == _CONTROLLER_PHASE and self._component != "display")
        ):
            return firmware.progress
        return None

    @override
    async def async_install(
        self, version: str | None, backup: bool, **kwargs: object
    ) -> None:
        """Install the offered firmware without a version or backup override."""
        if self.installed_version is None:
            raise ServiceValidationError(
                translation_domain="update",
                translation_key="no_update_available",
                translation_placeholders={"entity_id": self.entity_id},
            )
        await self.async_command(
            self.coordinator.client.start_firmware_update(self._component)
        )
