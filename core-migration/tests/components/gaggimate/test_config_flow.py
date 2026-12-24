"""Test the GaggiMate config flow through Home Assistant."""

from ipaddress import IPv4Address
from unittest.mock import patch

from gaggimate_client import GaggiMateConnectionError, GaggiMateDeviceError
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.gaggimate.const import CONF_REGISTRY_ID, DOMAIN
from homeassistant.config_entries import SOURCE_IGNORE, SOURCE_USER, SOURCE_ZEROCONF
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

    mock_client.device_id = DEVICE_ID
    mock_client.publish(None, True)
    mock_client.publish(93, True)
    mock_client.publish(93, True)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result.get("type") is FlowResultType.CREATE_ENTRY
    assert result.get("data") == {
        CONF_HOST: "gaggimate.local",
        CONF_PORT: 80,
        CONF_REGISTRY_ID: DEVICE_ID,
    }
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
    mock_client.device_id = DEVICE_ID
    mock_client.publish(93, True)
    mock_client.publish(93, True)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result.get("type") is FlowResultType.CREATE_ENTRY
    assert result.get("data") == {
        CONF_HOST: "192.0.2.4",
        CONF_PORT: 8080,
        CONF_REGISTRY_ID: DEVICE_ID,
    }
    entry = result.get("result")
    assert entry is not None
    assert entry.unique_id == DEVICE_ID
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
    assert result.get("errors") == {"base": "identity_required"}
    mock_client.device_id = "54a45661-0cd8-4cef-8cca-434fbf1f0b0a"
    mock_client.publish(93, True)
    result = await flow.async_configure(result["flow_id"], {})
    assert result.get("errors") == {"base": "wrong_device"}
    mock_client.device_id = DEVICE_ID
    mock_client.publish(93, True)
    mock_client.publish(93, True)
    result = await flow.async_configure(result["flow_id"], {})
    assert result.get("type") is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == DEVICE_ID
    await hass.async_block_till_done()


async def test_identity_required(hass: HomeAssistant, mock_client: FakeClient) -> None:
    """Never create new endpoint-only entries, even after a failed identity request."""
    flow = hass.config_entries.flow
    data = {CONF_HOST: "coffee.local", CONF_PORT: 80}
    mock_client.publish(93, True)
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER}, data=data)
    assert result.get("errors") == {"base": "identity_required"}
    with patch.object(
        mock_client,
        "fetch_device_id",
        side_effect=GaggiMateDeviceError("device_identity_unavailable"),
    ):
        result = await flow.async_configure(result["flow_id"], data)
    assert result.get("errors") == {"base": "identity_unavailable"}
    assert not hass.config_entries.async_entries(DOMAIN)
    mock_client.device_id = DEVICE_ID
    mock_client.publish(93, True)
    mock_client.publish(93, True)
    result = await flow.async_configure(result["flow_id"], data)
    assert result.get("type") is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_reconfigure(hass: HomeAssistant, mock_client: FakeClient) -> None:
    """Verify a move, preserve identity and registry metadata, then reload."""
    old = {CONF_HOST: "coffee.local", CONF_PORT: 80, CONF_REGISTRY_ID: DEVICE_ID}
    entry = MockConfigEntry(
        domain=DOMAIN, version=2, unique_id=DEVICE_ID, data=old, title="Kitchen"
    )
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result.get("step_id") == "user"
    configure = hass.config_entries.flow.async_configure
    data = {CONF_HOST: " New.LOCAL. ", CONF_PORT: 8080}
    mock_client.device_id = "54a45661-0cd8-4cef-8cca-434fbf1f0b0a"
    mock_client.publish(93, True)
    result = await configure(result["flow_id"], data)
    assert result.get("errors") == {"base": "wrong_device"}
    assert entry.data == old
    mock_client.device_id = DEVICE_ID
    mock_client.publish(93, True)
    mock_client.publish(93, True)
    result = await configure(result["flow_id"], data)
    assert result.get("reason") == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data == {**old, CONF_HOST: "new.local", CONF_PORT: 8080}
    assert entry.title == "Kitchen"
    assert entry.unique_id == DEVICE_ID
    assert entry.runtime_data.registry_id == DEVICE_ID
    assert mock_client.connections == 3


async def test_legacy_reconfigure(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Do not bind an unverified legacy entry at a different address."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reconfigure_flow(hass)
    assert result.get("reason") == "identity_required"


@pytest.mark.parametrize("ignored", [True, False])
async def test_known_discovery(
    hass: HomeAssistant, mock_client: FakeClient, ignored: bool
) -> None:
    """Do not probe an ignored announcement or an unchanged address."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        source=SOURCE_IGNORE if ignored else SOURCE_USER,
        unique_id=DEVICE_ID,
        data={} if ignored else {CONF_HOST: "192.0.2.4", CONF_PORT: 8080},
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovery_info(DEVICE_ID)
    )
    assert result.get("reason") == "already_configured"
    assert not mock_client.connections


async def test_removed_during_rediscovery(
    hass: HomeAssistant, mock_client: FakeClient
) -> None:
    """Never recreate an entry removed during verification."""
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=DEVICE_ID, data={CONF_HOST: "old.local"}
    )
    entry.add_to_hass(hass)

    async def remove_entry() -> str:
        await hass.config_entries.async_remove(entry.entry_id)
        return DEVICE_ID

    mock_client.publish(93, True)
    with patch.object(mock_client, "fetch_device_id", remove_entry):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovery_info(DEVICE_ID)
        )
    assert result.get("reason") == "already_configured"
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_reconfigure_occupied_address(
    hass: HomeAssistant, mock_client: FakeClient, mock_config_entry: MockConfigEntry
) -> None:
    """Never take an endpoint already in use by another machine."""
    original = {CONF_HOST: "kitchen.local", CONF_PORT: 80}
    entry = MockConfigEntry(
        domain=DOMAIN, version=2, unique_id=DEVICE_ID, data=original
    )
    entry.add_to_hass(hass)
    mock_config_entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], dict(mock_config_entry.data)
    )
    assert result.get("reason") == "already_configured"
    assert not mock_client.connections
    assert entry.data == original
