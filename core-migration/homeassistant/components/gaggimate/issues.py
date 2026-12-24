"""Manage entry-scoped GaggiMate repair issues."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN


@callback
def async_set_issue(
    hass: HomeAssistant, entry: ConfigEntry, category: str, translation_key: str | None
) -> None:
    """Replace or clear the current failure for this entry and category."""
    issue_id = f"{category}_{entry.entry_id}"
    if translation_key is None:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        config_entry_id=entry.entry_id,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=translation_key,
        translation_placeholders={"name": entry.title},
    )
