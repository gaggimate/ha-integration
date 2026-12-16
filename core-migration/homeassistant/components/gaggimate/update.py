"""Firmware updates for GaggiMate."""

from typing import Literal, override

from homeassistant.components.update import (
    UpdateDeviceClass,
    UpdateEntity,
    UpdateEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator
from .entity import GaggiMateEntity, async_add_supported

PARALLEL_UPDATES = 0

type FirmwareComponent = Literal["display", "controller", "both"]

_DISPLAY_PHASE = 1
_CONTROLLER_PHASE = 3
_FINISHED_PHASE = 4


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GaggiMateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up firmware update entities once OTA settings are reported."""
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


class GaggiMateUpdate(GaggiMateEntity, UpdateEntity):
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
        self._component = component

    @property
    @override
    def supported(self) -> bool:
        """Return whether the machine has reported OTA settings."""
        firmware = self.coordinator.snapshot.firmware
        return (
            firmware.update_channel is not None
            or firmware.display_update_available is not None
            or firmware.controller_update_available is not None
        )

    @property
    @override
    def installed_version(self) -> str | None:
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
        return display if display == controller else f"{display} / {controller}"

    @property
    @override
    def latest_version(self) -> str | None:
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
        if False in flags:
            return self.installed_version
        return None

    @override
    def version_is_newer(self, latest_version: str, installed_version: str) -> bool:
        """Honor the channel's offered version regardless of version ordering."""
        return latest_version != installed_version

    @property
    @override
    def in_progress(self) -> bool:
        """Return whether a device-wide firmware update is running."""
        return self.coordinator.snapshot.firmware.updating

    @property
    @override
    def update_percentage(self) -> int | None:
        """Return the percentage for an active phase relevant to this target."""
        firmware = self.coordinator.snapshot.firmware
        if not firmware.updating:
            return None
        if (
            firmware.phase == _FINISHED_PHASE
            or (firmware.phase == _DISPLAY_PHASE and self._component != "controller")
            or (firmware.phase == _CONTROLLER_PHASE and self._component != "display")
        ):
            return firmware.progress
        return None

    @override
    async def async_install(
        self, version: str | None, backup: bool, **kwargs: object
    ) -> None:
        """Install the offered firmware without a version or backup override."""
        await self.async_command(
            self.coordinator.client.start_firmware_update(self._component)
        )
