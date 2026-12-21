"""A device must only be configurable once, whether it was added manually or discovered."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.gaggimate.const import DOMAIN

from .test_config_flow_translations import _info

IP = "192.168.1.50"
HOSTNAME = "gaggimate-new.local"


def _add_entry(hass: HomeAssistant, unique_id: str, host: str) -> None:
    MockConfigEntry(domain=DOMAIN, unique_id=unique_id, data={CONF_HOST: host, CONF_PORT: 80}).add_to_hass(hass)


async def _discover(hass: HomeAssistant) -> config_entries.ConfigFlowResult:
    with patch(
        "custom_components.gaggimate.config_flow.validate_connection",
        AsyncMock(return_value={"title": "x", "unique_id": IP}),
    ):
        return await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=_info()
        )


@pytest.mark.parametrize(
    ("unique_id", "host"),
    [
        pytest.param(IP, IP, id="added-manually-by-ip"),
        pytest.param(HOSTNAME, HOSTNAME, id="added-manually-by-hostname"),
        pytest.param(HOSTNAME, IP, id="added-by-discovery"),
    ],
)
async def test_zeroconf_aborts_for_configured_device(hass: HomeAssistant, unique_id: str, host: str) -> None:
    _add_entry(hass, unique_id, host)
    result = await _discover(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_zeroconf_still_offers_a_second_device(hass: HomeAssistant) -> None:
    _add_entry(hass, "192.168.1.51", "192.168.1.51")
    result = await _discover(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "discovery_confirm"


@pytest.mark.parametrize("host", [IP, HOSTNAME])
async def test_user_flow_aborts_for_discovered_device(hass: HomeAssistant, host: str) -> None:
    _add_entry(hass, HOSTNAME, IP)
    with patch(
        "custom_components.gaggimate.config_flow.validate_connection",
        AsyncMock(return_value={"title": "x", "unique_id": host}),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}, data={CONF_HOST: host, CONF_PORT: 80}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
