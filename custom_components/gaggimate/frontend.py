"""Serve and register the GaggiMate Lovelace card."""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

CARD_FILE = Path(__file__).parent / "frontend" / "gaggimate-card.js"
CARD_URL = "/gaggimate/gaggimate-card.js"


async def async_register_card(hass: HomeAssistant) -> None:
    """Serve the card and add it to every dashboard, if HTTP and the frontend are loaded."""
    if hass.http is None or "frontend" not in hass.config.components:
        return
    # Imported lazily: the frontend is only an after-dependency.
    from homeassistant.components.frontend import add_extra_js_url
    from homeassistant.components.http import StaticPathConfig

    digest = await hass.async_add_executor_job(lambda: hashlib.sha256(CARD_FILE.read_bytes()).hexdigest()[:8])
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(CARD_FILE), True)])
    add_extra_js_url(hass, f"{CARD_URL}?v={digest}")
    _LOGGER.debug("Registered GaggiMate card at %s", CARD_URL)
