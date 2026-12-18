"""Shot and machine events for GaggiMate."""

import math
from typing import override

from gaggimate_client import MachineEvent

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import GaggiMateConfigEntry, GaggiMateCoordinator
from .entity import GaggiMateEntity, async_add_supported

PARALLEL_UPDATES = 0

type EventFields = tuple[tuple[str, str, type[int | float | str]], ...]
type EventMap = dict[str, tuple[str, EventFields]]

_SHOT_EVENTS: EventMap = {
    "evt:history-shot-saved": ("shot_saved", (("shot_id", "id", int),)),
    "evt:shot-finished-stats": (
        "shot_finished",
        (
            ("max_pressure_bar", "maxPressure", float),
            ("avg_flow_ml_s", "avgFlow", float),
        ),
    ),
}
_MACHINE_EVENTS: EventMap = {
    "evt:scale:disconnect": (
        "scale_disconnected",
        (("name", "name", str), ("address", "address", str)),
    ),
    "evt:autotune-result": ("autotune_result", (("pid", "pid", str),)),
    "evt:autotune-failed": ("autotune_failed", ()),
}


def _event_value(
    value: object, field_type: type[int | float | str]
) -> int | float | str | None:
    """Normalize known payload fields without exposing arbitrary device data."""
    if field_type is str:
        return value if isinstance(value, str) else None
    if isinstance(value, bool):
        return None
    if field_type is int:
        return value if isinstance(value, int) else None
    if isinstance(value, (int, float)):
        try:
            number = float(value)
        except OverflowError:
            return None
        return number if math.isfinite(number) else None
    return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GaggiMateConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the shot and machine event entities."""
    coordinator = entry.runtime_data
    async_add_supported(
        entry,
        async_add_entities,
        [
            GaggiMateEvent(coordinator, "shot_events", _SHOT_EVENTS),
            GaggiMateEvent(coordinator, "machine_events", _MACHINE_EVENTS),
        ],
    )


class GaggiMateEvent(GaggiMateEntity, EventEntity):  # pyright: ignore[reportIncompatibleVariableOverride]
    """Expose a group of known machine events."""

    def __init__(
        self, coordinator: GaggiMateCoordinator, key: str, events: EventMap
    ) -> None:
        """Initialize an event entity for one group of device events."""
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._attr_event_types = [event_type for event_type, _ in events.values()]
        self._events = events

    @property
    @override
    def supported(self) -> bool:
        """Return whether the event entity can be added."""
        return True

    @override
    async def async_added_to_hass(self) -> None:
        """Subscribe to machine events for the lifetime of the entity."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_machine_event_listener(self._async_handle_event)
        )

    @callback
    def _async_handle_event(self, event: MachineEvent) -> None:
        """Publish a recognized event and its allowlisted attributes."""
        if (mapping := self._events.get(event.kind)) is None:
            return
        event_type, fields = mapping
        self._trigger_event(
            event_type,
            {
                attribute: _event_value(event.payload.get(key), field_type)
                for attribute, key, field_type in fields
            },
        )
        self.async_write_ha_state()
