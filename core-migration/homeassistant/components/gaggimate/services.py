"""Services for the GaggiMate integration."""

import asyncio
from enum import StrEnum
import logging

from gaggimate_client import GaggiMateClient, GaggiMateError, ShotRecord
import probatio

from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from .const import DOMAIN
from .coordinator import GaggiMateConfigEntry

_LOGGER = logging.getLogger(__name__)
_ANNOTATION_FIELDS = ("rating", "beanType", "grindSetting", "notes")


class GaggiMateService(StrEnum):
    """Store keys for GaggiMate services."""

    TRIM_SHOT_HISTORY = "trim_shot_history"


class GaggiMateServiceArgument(StrEnum):
    """Store keys for GaggiMate service arguments."""

    MAX_SHOTS = "max_shots"
    KEEP_ANNOTATED = "keep_annotated"


def _retention_limit(value: object) -> int:
    """Reject booleans and fractional limits instead of truncating to one shot."""
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or value < 1:
        raise probatio.Invalid("Expected a positive integer")
    return value


_TRIM_SHOT_HISTORY_SCHEMA = probatio.Schema(
    {
        probatio.Required(GaggiMateServiceArgument.MAX_SHOTS): _retention_limit,
        probatio.Optional(
            GaggiMateServiceArgument.KEEP_ANNOTATED, default=True
        ): cv.boolean,
    }
)


def _shot_order(shot: ShotRecord) -> tuple[int, int]:
    """Order by timestamp, with numeric shot IDs breaking ties as in HACS."""
    try:
        shot_id = int(shot.id)
    except ValueError:
        shot_id = 0
    return shot.timestamp, shot_id


async def _async_unannotated_shots(
    client: GaggiMateClient, machine: str, history: list[ShotRecord]
) -> tuple[list[ShotRecord], bool]:
    """Return eligible shots and whether any notes could not be read."""
    failed = False
    # Index flags are not reliable for notes without a rating.
    candidates: list[ShotRecord] = []
    for shot in history:
        try:
            notes = await client.get_history_notes(shot.id)
        except GaggiMateError as err:
            _LOGGER.warning(
                "Could not read notes for shot %s on %s; keeping it: %s",
                shot.id,
                machine,
                err,
            )
            failed = True
            continue
        if not shot.rating and all(
            notes.get(field) in (None, "", 0) for field in _ANNOTATION_FIELDS
        ):
            candidates.append(shot)

    return candidates, failed


async def _async_trim_machine(
    client: GaggiMateClient, machine: str, max_shots: int, keep_annotated: bool
) -> bool:
    """Trim one machine and return whether any operation failed."""
    try:
        history = await client.fetch_history()
    except GaggiMateError as err:
        _LOGGER.warning("Could not read shot history on %s: %s", machine, err)
        return True

    if len(history) <= max_shots:
        return False

    # The client sends IDs as strings. A duplicate could delete a retained shot.
    if len({str(shot.id) for shot in history}) != len(history):
        _LOGGER.warning("Duplicate shot IDs on %s; skipping trim", machine)
        return True

    history.sort(key=_shot_order)
    failed = False
    candidates = history
    if keep_annotated:
        candidates, failed = await _async_unannotated_shots(client, machine, history)

    for index, shot in enumerate(candidates[:-max_shots], start=1):
        try:
            await client.delete_history_item(shot.id)
        except GaggiMateError as err:
            _LOGGER.warning("Could not delete shot %s on %s: %s", shot.id, machine, err)
            failed = True
        if index % 10 == 0:
            await asyncio.sleep(0.1)
    return failed


async def _async_trim_shot_history(call: ServiceCall) -> None:
    """Trim shot history independently on each loaded GaggiMate machine."""
    entries: list[GaggiMateConfigEntry] = call.hass.config_entries.async_loaded_entries(
        DOMAIN
    )
    if not entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="no_devices"
        )

    max_shots = call.data[GaggiMateServiceArgument.MAX_SHOTS]
    keep_annotated = call.data[GaggiMateServiceArgument.KEEP_ANNOTATED]
    failed_machines = [
        entry.title
        for entry in entries
        if await _async_trim_machine(
            entry.runtime_data.client, entry.title, max_shots, keep_annotated
        )
    ]

    if failed_machines:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="trim_problems",
            translation_placeholders={"machines": ", ".join(failed_machines)},
        )


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the GaggiMate services."""
    async_register_admin_service(
        hass,
        DOMAIN,
        GaggiMateService.TRIM_SHOT_HISTORY,
        _async_trim_shot_history,
        schema=_TRIM_SHOT_HISTORY_SCHEMA,
    )
