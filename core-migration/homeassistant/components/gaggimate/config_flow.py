"""Configure a local GaggiMate connection."""

from contextlib import aclosing
import logging
from typing import Any, override

from gaggimate_client import GaggiMateError
import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT

from .client import async_first_sample, create_client
from .const import DEFAULT_PORT, DOMAIN

_LOGGER = logging.getLogger(__name__)
_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): str,
        probatio.Required(CONF_PORT, default=DEFAULT_PORT): probatio.Port(),
    }
)


class GaggiMateConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up GaggiMate by its local network address."""

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate the address and confirm that the machine sends telemetry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host: str = user_input[CONF_HOST].strip().lower().removesuffix(".")
            port: int = user_input[CONF_PORT]
            entry_data = {CONF_HOST: host, CONF_PORT: port}
            self._async_abort_entries_match(entry_data)
            try:
                client = create_client(self.hass, host, port)
            except ValueError:
                errors[CONF_HOST] = "invalid_host"
            else:
                try:
                    async with client, aclosing(client.snapshots()) as stream:
                        await async_first_sample(stream)
                except GaggiMateError:
                    errors["base"] = "cannot_connect"
                except Exception:
                    _LOGGER.exception(
                        "Unexpected error validating a GaggiMate connection"
                    )
                    errors["base"] = "unknown"
                else:
                    self._async_abort_entries_match(entry_data)
                    return self.async_create_entry(title=host, data=entry_data)

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_SCHEMA, user_input),
            errors=errors,
        )
