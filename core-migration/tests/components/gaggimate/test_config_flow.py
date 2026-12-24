"""Test the GaggiMate config flow through Home Assistant."""

from ipaddress import IPv4Address

from gaggimate_client import GaggiMateConnectionError
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.gaggimate.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .conftest import DEVICE_ID, FakeClient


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


def discovery_info(device_id: str = "untrusted") -> ZeroconfServiceInfo:
    """Build a discovery announcement with an untrusted TXT identifier."""
    address = IPv4Address("192.0.2.4")
    return ZeroconfServiceInfo(
        ip_address=address,
        ip_addresses=[address],
        port=8080,
        hostname="coffee.local.",
        type="_gaggimate._tcp.local.",
        name="Coffee._gaggimate._tcp.local.",
        properties={"id": device_id},
    )


async def test_discovery_confirmation(
    hass: HomeAssistant, mock_client: FakeClient
) -> None:
    """Require confirmation and telemetry, not a purported TXT identifier."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovery_info()
    )
    assert result.get("step_id") == "discovery_confirm"
    assert result.get("description_placeholders") == {
        "host": "192.0.2.4",
        "port": "8080",
    }
    assert not mock_client.connections
    mock_client.updates.put_nowait(None)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result.get("errors") == {"base": "cannot_connect"}
    assert not mock_client.open
    mock_client.publish(93, True)
    mock_client.publish(93, True)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result.get("type") is FlowResultType.CREATE_ENTRY
    assert result.get("data") == {CONF_HOST: "192.0.2.4", CONF_PORT: 8080}
    entry = result.get("result")
    assert entry is not None
    assert entry.unique_id is None
    assert entry.version == 2
    await hass.async_block_till_done()


@pytest.mark.parametrize("host", [" Coffee.LOCAL. ", "192.0.2.5"])
async def test_legacy_endpoint(
    hass: HomeAssistant, mock_client: FakeClient, host: str
) -> None:
    """Reject both known aliases and never move a machine on rediscovery."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        source=SOURCE_ZEROCONF,
        unique_id="coffee.local",
        data={CONF_HOST: "192.0.2.5"},
    )
    entry.add_to_hass(hass)
    for source, data in (
        (SOURCE_USER, {CONF_HOST: host, CONF_PORT: 80}),
        (SOURCE_ZEROCONF, discovery_info()),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": source}, data=data
        )
        assert result.get("type") is FlowResultType.ABORT
        assert result.get("reason") == "already_configured"
    assert not mock_client.connections
    assert entry.data == {CONF_HOST: "192.0.2.5"}
    assert entry.unique_id == "coffee.local"


async def test_manual_alias(hass: HomeAssistant, mock_client: FakeClient) -> None:
    """Reject an alias without overwriting the user's endpoint."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=DEVICE_ID,
        data={CONF_HOST: "coffee.local", CONF_PORT: 80},
    )
    entry.add_to_hass(hass)
    mock_client.device_id = DEVICE_ID
    mock_client.publish(93, True)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={CONF_HOST: "192.0.2.4", CONF_PORT: 80},
    )
    assert result.get("reason") == "already_configured"
    assert entry.data[CONF_HOST] == "coffee.local"


@pytest.mark.parametrize(
    "reported", [None, "54a45661-0cd8-4cef-8cca-434fbf1f0b0a", DEVICE_ID]
)
async def test_verified_rediscovery(
    hass: HomeAssistant, mock_client: FakeClient, reported: str | None
) -> None:
    """Only a matching socket may move an existing entry to a new address."""
    old = {CONF_HOST: "192.0.2.3", CONF_PORT: 80, "legacy_host": "coffee.local"}
    entry = MockConfigEntry(domain=DOMAIN, version=2, unique_id=DEVICE_ID, data=old)
    entry.add_to_hass(hass)
    mock_client.device_id = reported
    mock_client.publish(93, True)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_ZEROCONF},
        data=discovery_info(DEVICE_ID.upper()),
    )
    assert result.get("reason") == "already_configured"
    assert mock_client.connections == 1
    assert entry.data == (
        {**old, CONF_HOST: "192.0.2.4", CONF_PORT: 8080}
        if reported == DEVICE_ID
        else old
    )


async def test_second_discovery(
    hass: HomeAssistant, mock_client: FakeClient, mock_config_entry: MockConfigEntry
) -> None:
    """Verify TXT identity after confirmation, even with another machine present."""
    mock_config_entry.add_to_hass(hass)
    flow = hass.config_entries.flow
    result = await flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovery_info(DEVICE_ID)
    )
    assert result.get("step_id") == "discovery_confirm"
    assert not mock_client.connections
    mock_client.publish(93, True)
    result = await flow.async_configure(result["flow_id"], {})
    assert result.get("errors") == {"base": "cannot_connect"}
    mock_client.device_id = DEVICE_ID
    mock_client.publish(93, True)
    mock_client.publish(93, True)
    result = await flow.async_configure(result["flow_id"], {})
    assert result.get("type") is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == DEVICE_ID
    await hass.async_block_till_done()
