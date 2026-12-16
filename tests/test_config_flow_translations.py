"""Config flow / services translations coverage (chg004 step 5)."""
from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import yaml
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.gaggimate.config_flow import CannotConnect
from custom_components.gaggimate.const import DOMAIN

from .test_translations import COMPONENT, DA, EN, STRINGS

try:
    from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
except ImportError:  # older HA
    from homeassistant.components.zeroconf import ZeroconfServiceInfo

FLOW = COMPONENT / "config_flow.py"
SERVICES = yaml.safe_load((COMPONENT / "services.yaml").read_text(encoding="utf-8"))
ALL = (("strings", STRINGS), ("en", EN), ("da", DA))


def _info() -> ZeroconfServiceInfo:
    return ZeroconfServiceInfo(
        ip_address="192.168.1.50",
        ip_addresses=["192.168.1.50"],
        port=80,
        hostname="gaggimate-new.local.",
        type="_gaggimate._tcp.local.",
        name="gaggimate-new._gaggimate._tcp.local.",
        properties={},
    )


def test_config_flow_abort_reasons_are_translated() -> None:
    source = FLOW.read_text(encoding="utf-8")
    reasons = set(re.findall(r'reason="([^"]+)"', source)) | {"already_configured"}
    assert {"cannot_connect", "unknown"} <= reasons
    for name, data in ALL:
        missing = reasons - set(data["config"]["abort"])
        assert not missing, f"{name}: abort reasons missing {missing}"


def test_config_flow_error_keys_are_translated() -> None:
    source = FLOW.read_text(encoding="utf-8")
    errors = set(re.findall(r'errors\[(?:"base"|CONF_HOST|CONF_PORT)\]\s*=\s*"([^"]+)"', source))
    assert {"cannot_connect", "unknown", "host_required", "invalid_port"} <= errors
    for name, data in ALL:
        missing = errors - set(data["config"]["error"])
        assert not missing, f"{name}: error keys missing {missing}"


def test_flow_title_defined_with_name_placeholder() -> None:
    for name, data in ALL:
        assert "{name}" in data["config"]["flow_title"], name


async def test_zeroconf_unexpected_exception_aborts_unknown(hass: HomeAssistant) -> None:
    with patch(
        "custom_components.gaggimate.config_flow.validate_connection",
        AsyncMock(side_effect=RuntimeError("boom")),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=_info()
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unknown"


async def test_zeroconf_cannot_connect_aborts(hass: HomeAssistant) -> None:
    with patch(
        "custom_components.gaggimate.config_flow.validate_connection",
        AsyncMock(side_effect=CannotConnect("x")),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=_info()
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_zeroconf_success_sets_title_placeholders(hass: HomeAssistant) -> None:
    with patch(
        "custom_components.gaggimate.config_flow.validate_connection",
        AsyncMock(return_value={"title": "x"}),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=_info()
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "discovery_confirm"
    flow = hass.config_entries.flow.async_get(result["flow_id"])
    assert "name" in flow["context"]["title_placeholders"]
    assert flow["context"]["title_placeholders"]["name"]


@pytest.mark.parametrize(
    ("data", "errors"),
    [
        ({"host": "  ", "port": 80}, {"host": "host_required"}),
        ({"host": "gaggimate.local", "port": 0}, {"port": "invalid_port"}),
        ({"host": "gaggimate.local", "port": 65536}, {"port": "invalid_port"}),
        ({"host": "", "port": -1}, {"host": "host_required", "port": "invalid_port"}),
    ],
)
async def test_user_rejects_invalid_input_without_connecting(
    hass: HomeAssistant, data: dict, errors: dict
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch("custom_components.gaggimate.config_flow.validate_connection", new_callable=AsyncMock) as connect:
        result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors
    connect.assert_not_called()


@pytest.mark.parametrize(("port_input", "port"), [({}, 80), ({"port": 1}, 1), ({"port": 65535}, 65535)])
async def test_user_connects_with_normalized_host_and_valid_port(
    hass: HomeAssistant, port_input: dict, port: int
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "custom_components.gaggimate.config_flow.validate_connection",
        new_callable=AsyncMock,
        side_effect=CannotConnect("offline"),
    ) as connect:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "  gaggimate.local  ", **port_input}
        )
    connect.assert_awaited_once_with(hass, "gaggimate.local", port)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


def test_services_yaml_has_no_name_or_description() -> None:
    assert SERVICES
    for service, body in SERVICES.items():
        assert "name" not in body and "description" not in body, service
        for field, fbody in (body.get("fields") or {}).items():
            assert "name" not in fbody and "description" not in fbody, f"{service}.{field}"


def test_services_translated_in_all_languages() -> None:
    assert STRINGS == EN
    for name, data in ALL:
        services = data["services"]
        assert set(services) == set(SERVICES), name
        for service, body in SERVICES.items():
            node = services[service]
            assert node["name"].strip() and node["description"].strip(), f"{name}.{service}"
            fields = set((body.get("fields") or {}))
            assert set(node.get("fields", {})) == fields, f"{name}.{service} field names differ"
            for field in fields:
                f = node["fields"][field]
                assert f["name"].strip() and f["description"].strip(), f"{name}.{service}.{field}"
