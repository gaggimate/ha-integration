"""Configure a local GaggiMate connection."""

from contextlib import aclosing
from ipaddress import ip_address
import logging
from typing import Any, override

from gaggimate_client import GaggiMateDeviceError, GaggiMateError, normalize_device_id
import probatio

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_ZEROCONF,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .client import async_probe, create_client
from .const import CONF_REGISTRY_ID, DEFAULT_PORT, DOMAIN

_LOGGER = logging.getLogger(__name__)
_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): str,
        probatio.Required(CONF_PORT, default=DEFAULT_PORT): probatio.Port(),
    }
)


def _normalize_host(host: str) -> str:
    """Compare endpoints without changing the historical registry prefix."""
    host = host.strip().lower().removesuffix(".")
    try:
        return str(ip_address(host))
    except ValueError:
        return host


class GaggiMateConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up GaggiMate by its local network address."""

    VERSION = 2
    _advertised_id: str | None = None
    _host: str
    _port: int

    def _configured(self, host: str, port: int) -> bool:
        """Reject known endpoints, including HACS Zeroconf hostname aliases."""
        for entry in self._async_current_entries():
            if (
                self.source == SOURCE_RECONFIGURE
                and entry is self._get_reconfigure_entry()
            ):
                continue
            if self.source == SOURCE_ZEROCONF and not self._advertised_id:
                return True
            if entry.data.get(CONF_PORT, DEFAULT_PORT) != port:
                continue
            saved_host = entry.data.get(CONF_HOST)
            if (
                isinstance(saved_host, str) and host == _normalize_host(saved_host)
            ) or (
                entry.source == SOURCE_ZEROCONF
                and entry.unique_id
                and not normalize_device_id(entry.unique_id)
                and host == _normalize_host(entry.unique_id)
            ):
                return True
        return False

    @override
    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Use TXT as a hint only; verify a changed endpoint on its own socket."""
        self._advertised_id = normalize_device_id(discovery_info.properties.get("id"))
        if not self._advertised_id:
            await self._async_handle_discovery_without_unique_id()
        self._host = discovery_info.host
        self._port = discovery_info.port or DEFAULT_PORT
        if self._advertised_id:
            existing = await self.async_set_unique_id(self._advertised_id)
            if self._configured(self._host, self._port):
                return self.async_abort(reason="already_configured")
            if existing is not None:
                if CONF_HOST not in existing.data:
                    return self.async_abort(reason="already_configured")
                await self._async_validate(self._host, self._port, rediscovery=True)
                return self.async_abort(reason="already_configured")
        self.context["title_placeholders"] = {"name": self._host}
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Connect to the advertised address only after explicit confirmation."""
        errors = {}
        if user_input is not None:
            result = await self._async_validate(self._host, self._port)
            if not isinstance(result, str):
                return result
            errors["base"] = result
        return self.async_show_form(
            step_id="discovery_confirm",
            description_placeholders={"host": self._host, "port": str(self._port)},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the endpoint only for a previously identified installation."""
        entry = self._get_reconfigure_entry()
        if not normalize_device_id(entry.unique_id):
            return self.async_abort(reason="identity_required")
        return await self.async_step_user(user_input)

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate the address and confirm that the machine sends telemetry."""
        errors = {}
        if user_input is not None:
            host = _normalize_host(user_input[CONF_HOST])
            result = await self._async_validate(host, user_input[CONF_PORT])
            if not isinstance(result, str):
                return result
            errors[CONF_HOST if result == "invalid_host" else "base"] = result
        suggestions = user_input
        if self.source == SOURCE_RECONFIGURE and suggestions is None:
            suggestions = dict(self._get_reconfigure_entry().data)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_SCHEMA, suggestions),
            errors=errors,
        )

    async def _async_validate(
        self, host: str, port: int, *, rediscovery: bool = False
    ) -> ConfigFlowResult | str:
        """Require live telemetry and check again for races during the probe."""
        if self._configured(host, port):
            return self.async_abort(reason="already_configured")
        try:
            client = create_client(self.hass, host, port)
        except ValueError:
            return "invalid_host"
        try:
            async with client, aclosing(client.snapshots()) as stream:
                _, device_id = await async_probe(client, stream)
        except GaggiMateDeviceError:
            return "identity_unavailable"
        except GaggiMateError:
            return "cannot_connect"
        except Exception:
            _LOGGER.exception("Unexpected error validating a GaggiMate connection")
            return "unknown"
        if self._configured(host, port):
            return self.async_abort(reason="already_configured")
        if not device_id:
            return "identity_required"
        if self._advertised_id and device_id != self._advertised_id:
            return "wrong_device"
        data: dict[str, Any] = {CONF_HOST: host, CONF_PORT: port}
        if self.source == SOURCE_RECONFIGURE:
            entry = self._get_reconfigure_entry()
            if device_id != normalize_device_id(entry.unique_id):
                return "wrong_device"
            return self.async_update_reload_and_abort(entry, data_updates=data)
        await self.async_set_unique_id(device_id)
        if rediscovery:
            self._abort_if_unique_id_configured(updates=data)
            # The entry may have been removed while the probe was running.
            return self.async_abort(reason="already_configured")
        self._abort_if_unique_id_configured()
        data[CONF_REGISTRY_ID] = device_id
        return self.async_create_entry(title=host, data=data)
