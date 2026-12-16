"""Test the GaggiMate config flow through Home Assistant."""

from gaggimate_client import GaggiMateConnectionError
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.gaggimate.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import FakeClient


async def test_user_recovers_from_connection_failure(
    hass: HomeAssistant, mock_client: FakeClient
) -> None:
    """Retry a failed connection and save the normalized endpoint."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result.get("type") is FlowResultType.FORM
    data = {CONF_HOST: " GaggiMate.local. ", CONF_PORT: 80}
    mock_client.updates.put_nowait(GaggiMateConnectionError("offline"))
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result.get("errors") == {"base": "cannot_connect"}
    assert not mock_client.open

    mock_client.publish(None, True)
    mock_client.publish(93, True)
    mock_client.publish(93, True)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result.get("type") is FlowResultType.CREATE_ENTRY
    assert result.get("data") == {CONF_HOST: "gaggimate.local", CONF_PORT: 80}
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (TimeoutError(), "cannot_connect"),
        (None, "cannot_connect"),
        (RuntimeError("unexpected"), "unknown"),
    ],
    ids=["telemetry_timeout", "stream_ended", "unexpected_error"],
)
async def test_connection_errors(
    hass: HomeAssistant, mock_client: FakeClient, error: Exception | None, reason: str
) -> None:
    """Show a translated setup error and close the connection on failure."""
    mock_client.updates.put_nowait(error)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={CONF_HOST: "gaggimate.local", CONF_PORT: 80},
    )
    assert result.get("type") is FlowResultType.FORM
    assert result.get("errors") == {"base": reason}
    assert not mock_client.open


async def test_invalid_host(hass: HomeAssistant) -> None:
    """Reject a URL rather than connecting to it."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={CONF_HOST: "http://gaggimate.local/ws", CONF_PORT: 80},
    )
    assert result.get("type") is FlowResultType.FORM
    assert result.get("errors") == {CONF_HOST: "invalid_host"}


async def test_duplicate_endpoint(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_client: FakeClient
) -> None:
    """Reject the same endpoint without opening a connection."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=dict(mock_config_entry.data)
    )
    assert result.get("type") is FlowResultType.ABORT
    assert result.get("reason") == "already_configured"
    assert mock_client.connections == 0
