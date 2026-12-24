"""Publish GaggiMate WebSocket measurements to Home Assistant."""

import asyncio
from collections.abc import Callable
from contextlib import aclosing, suppress
from dataclasses import dataclass
import logging

from gaggimate_client import (
    DeviceSnapshot,
    GaggiMateClient,
    GaggiMateConnectionError,
    GaggiMateDeviceError,
    GaggiMateError,
    MachineDetails,
    MachineEvent,
    normalize_device_id,
)

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .client import async_probe
from .const import CONF_LEGACY_HOST, CONF_REGISTRY_ID, DOMAIN
from .issues import async_set_issue

_LOGGER = logging.getLogger(__name__)
_MAX_RECONNECT_DELAY = 30


@dataclass(frozen=True, slots=True)
class GaggiMateData:
    """Measurements exposed by Home Assistant."""

    temperature_c: float | None
    pressure_bar: float | None
    pressure_supported: bool | None


@dataclass(frozen=True, slots=True)
class GaggiMateDeviceMetadata:
    """Device information reported by the machine."""

    model: str | None = None
    display_version: str | None = None
    controller_version: str | None = None


type GaggiMateConfigEntry = ConfigEntry[GaggiMateCoordinator]


class GaggiMateCoordinator(DataUpdateCoordinator[GaggiMateData]):
    """Own one push connection for the lifetime of a config entry."""

    config_entry: GaggiMateConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: GaggiMateConfigEntry, client: GaggiMateClient
    ) -> None:
        """Initialize the coordinator without connecting."""
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN)
        self.registry_id: str = entry.data.get(
            CONF_REGISTRY_ID, entry.data.get(CONF_LEGACY_HOST, entry.entry_id)
        )
        self._client = client
        self._verified = False
        self._machine_event_listeners: set[Callable[[MachineEvent], None]] = set()
        self.snapshot: DeviceSnapshot
        self.state: MachineDetails
        self.device_metadata = GaggiMateDeviceMetadata()

    @property
    def client(self) -> GaggiMateClient:
        """Keep actions off a newly opened socket until its probe succeeds."""
        if not self._verified:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            )
        return self._client

    async def async_start(self) -> None:
        """Start the entry task and wait for its first usable reading."""
        first_sample = asyncio.get_running_loop().create_future()
        task = self.config_entry.async_create_background_task(
            self.hass, self._async_run(first_sample), "gaggimate_websocket"
        )
        try:
            await first_sample
        except BaseException:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise

    async def _async_run(self, first_sample: asyncio.Future[None]) -> None:
        delay = 1
        while True:
            try:
                async with self._client, aclosing(self._client.snapshots()) as stream:
                    try:
                        snapshot, device_id = await async_probe(self._client, stream)
                    except GaggiMateDeviceError:
                        async_set_issue(
                            self.hass,
                            self.config_entry,
                            "identity",
                            "device_identity_unavailable",
                        )
                        raise
                    self._check_identity(device_id)
                    async_set_issue(self.hass, self.config_entry, "identity", None)
                    self._async_publish(snapshot)
                    self._verified = True
                    if not first_sample.done():
                        first_sample.set_result(None)
                    delay = 1
                    events = asyncio.create_task(self._async_read_events())
                    metadata = asyncio.create_task(self._async_fetch_metadata())
                    try:
                        async for snapshot in stream:
                            self._async_publish(snapshot)
                    finally:
                        self._verified = False
                        events.cancel()
                        metadata.cancel()
                        await asyncio.gather(events, metadata, return_exceptions=True)

            except Exception as err:
                if not first_sample.done():
                    first_sample.set_exception(err)
                    return
                self.async_set_update_error(err)
                if not isinstance(err, GaggiMateError):
                    raise
            else:
                self.async_set_update_error(
                    GaggiMateConnectionError("GaggiMate status stream closed")
                )
            await asyncio.sleep(delay)
            delay = min(delay * 2, _MAX_RECONNECT_DELAY)

    @callback
    def _check_identity(self, device_id: str | None) -> None:
        """Pin a verified installation without renaming existing registry rows."""
        entry = self.config_entry
        expected = normalize_device_id(entry.unique_id)
        if expected and device_id != expected:
            async_set_issue(
                self.hass,
                entry,
                "identity",
                "device_identity_changed" if device_id else "device_identity_missing",
            )
            raise GaggiMateConnectionError(
                "GaggiMate installation ID missing or changed"
            )
        if not device_id or expected:
            return
        entries = self.hass.config_entries
        if entries.async_entry_for_domain_unique_id(DOMAIN, device_id) is not None:
            async_set_issue(self.hass, entry, "identity", "device_identity_duplicate")
            raise GaggiMateConnectionError("GaggiMate installation already configured")
        entries.async_update_entry(entry, unique_id=device_id)

    async def _async_fetch_metadata(self) -> None:
        with suppress(GaggiMateError):
            await self._client.fetch_update_settings()
        with suppress(GaggiMateError):
            await self._client.list_profiles()

    async def _async_read_events(self) -> None:
        with suppress(GaggiMateConnectionError):
            while True:
                event = await self._client.next_event()
                for listener in tuple(self._machine_event_listeners):
                    listener(event)

    @callback
    def async_add_machine_event_listener(
        self, listener: Callable[[MachineEvent], None]
    ) -> Callable[[], None]:
        """Subscribe to discrete events for the lifetime of an entity."""
        self._machine_event_listeners.add(listener)
        return lambda: self._machine_event_listeners.discard(listener)

    @callback
    def _async_publish(self, snapshot: DeviceSnapshot) -> None:
        firmware = snapshot.firmware
        metadata = GaggiMateDeviceMetadata(
            model=firmware.hardware_model or self.device_metadata.model,
            display_version=firmware.display_version
            or self.device_metadata.display_version,
            controller_version=firmware.controller_version
            or self.device_metadata.controller_version,
        )
        if metadata != self.device_metadata:
            self.device_metadata = metadata
            entry_id = self.config_entry.entry_id
            dr.async_get(self.hass).async_get_or_create(
                config_entry_id=entry_id,
                identifiers={(DOMAIN, self.registry_id)},
                model=metadata.model,
                sw_version=metadata.display_version,
            )
        data = GaggiMateData(
            temperature_c=snapshot.measurements.temperature_c,
            pressure_bar=snapshot.measurements.pressure_bar,
            pressure_supported=snapshot.pressure_supported,
        )
        state = snapshot.details
        changed = (
            data != self.data
            or state != self.state
            or snapshot.profiles != self.snapshot.profiles
            or snapshot.brew_confirmation != self.snapshot.brew_confirmation
            or firmware != self.snapshot.firmware
        )
        self.snapshot = snapshot
        self.state = state
        if changed or not self.last_update_success:
            if not self.last_update_success:
                _LOGGER.info("Connection to GaggiMate restored")
            self.async_set_updated_data(data)
