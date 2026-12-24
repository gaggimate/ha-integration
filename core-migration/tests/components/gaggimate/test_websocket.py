"""Exercise Home Assistant and the real GaggiMate client over loopback."""

import asyncio

from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestServer
import pytest
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator

from homeassistant.components.gaggimate.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PORT, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .conftest import DEVICE_ID

_TEMPERATURE = "sensor.gaggimate_temperature"
_PRESSURE = "sensor.gaggimate_pressure"


async def _async_wait_for_state(
    hass: HomeAssistant, entity_id: str, value: float | str
) -> None:
    async with asyncio.timeout(5):
        while True:
            if (state := hass.states.get(entity_id)) is not None:
                if isinstance(value, str) and state.state == value:
                    return
                if (
                    isinstance(value, float)
                    and state.state
                    not in (
                        STATE_UNAVAILABLE,
                        STATE_UNKNOWN,
                    )
                    and float(state.state) == value
                ):
                    return
            await asyncio.sleep(0.01)


@pytest.mark.usefixtures("socket_enabled")
async def test_real_client_lifecycle(
    hass: HomeAssistant, hass_client: ClientSessionGenerator
) -> None:
    """Set up, process firmware frames, reconnect, reload, and close the socket."""
    ready: asyncio.Queue[web.WebSocketResponse] = asyncio.Queue()
    closed: asyncio.Queue[web.WebSocketResponse] = asyncio.Queue()
    commands: asyncio.Queue[dict[str, object]] = asyncio.Queue()

    async def websocket(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        try:
            await ws.send_json({"tp": "evt:status", "cp": True})
            await ws.send_json(
                {
                    "tp": "evt:status",
                    "ct": 93,
                    "pr": 0,
                    "m": 1,
                    "gact": 0,
                    "gt": 0,
                    "bta": True,
                    "puid": "brew",
                    "tt": 93,
                    "sys": {"s": "ready"},
                    "process": None,
                }
            )
            async for message in ws:
                assert message.type is WSMsgType.TEXT
                payload = message.json()
                if payload["tp"] == "req:identity":
                    await ws.send_json(
                        {
                            "tp": "res:identity",
                            "rid": payload["rid"],
                            "deviceId": DEVICE_ID,
                        }
                    )
                    continue
                if payload["tp"] == "req:profiles:list":
                    await ws.send_json(
                        {
                            "tp": "res:profiles:list",
                            "rid": payload["rid"],
                            "profiles": [
                                {"id": "brew", "label": "Espresso"},
                                {"id": "utility", "label": "Espresso"},
                                {"id": "other", "label": "Espresso (brew)"},
                            ],
                        }
                    )
                    continue
                if payload["tp"] == "req:profiles:select":
                    await ws.send_json(
                        {
                            "tp": "res:profiles:select",
                            "rid": payload["rid"],
                            "success": True,
                        }
                    )
                if payload != {"tp": "req:ota-settings"}:
                    commands.put_nowait(payload)
                    continue
                await ws.send_json(
                    {
                        "tp": "res:ota-settings",
                        "hardware": "GaggiMate Pro Rev 1.0",
                        "displayVersion": "v1.10.0",
                        "controllerVersion": "v1.9.9",
                        "channel": "latest",
                        "latestVersion": "v1.11.0",
                        "displayUpdateAvailable": True,
                    }
                )
                ready.put_nowait(ws)
        finally:
            closed.put_nowait(ws)
        return ws

    app = web.Application()
    app.router.add_get("/ws", websocket)
    async with TestServer(app) as server, asyncio.timeout(15):
        url = server.make_url("/")
        session = async_get_clientsession(hass)
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_USER},
            data={CONF_HOST: url.host, CONF_PORT: url.port},
        )
        assert result.get("type") is FlowResultType.CREATE_ENTRY
        entry = result.get("result")
        assert entry is not None
        assert entry.unique_id == DEVICE_ID
        ws = await ready.get()
        await hass.async_block_till_done()
        await _async_wait_for_state(hass, _TEMPERATURE, 93.0)
        assert await closed.get() is not ws  # The setup probe uses its own socket.

        entities = er.async_get(hass)
        pressure = entities.async_get(_PRESSURE)
        assert pressure is not None
        assert pressure.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        assert hass.states.get(_PRESSURE) is None

        registry = dr.async_get(hass)
        identifier = (DOMAIN, DEVICE_ID)
        diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, entry)
        assert DEVICE_ID not in str(diagnostics)
        assert diagnostics["controller_firmware_version"] == "v1.9.9"
        device = registry.async_get_device_by_identifier(identifier, entry.entry_id)
        assert device is not None
        assert device.model == "GaggiMate Pro Rev 1.0"
        assert device.sw_version == "v1.10.0"

        def entity_id(platform: str, key: str) -> str:
            entity = entities.async_get_entity_id(
                platform, DOMAIN, f"{DEVICE_ID}_{key}"
            )
            assert entity is not None
            return entity

        profile = entity_id("select", "profile_select")
        await _async_wait_for_state(hass, profile, "Espresso (brew)*")
        for label, identifier_value in [
            ("Espresso (utility)", "utility"),
            ("Espresso (brew)*", "brew"),
            ("Espresso (brew)", "other"),
        ]:
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": profile, "option": label},
                blocking=True,
            )
            assert (await commands.get())["id"] == identifier_value

        grind = entity_id("switch", "grind")
        by_weight = entity_id("switch", "grind_by_weight")
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": grind}, blocking=True
        )
        assert await commands.get() == {"tp": "req:grind:activate"}
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": by_weight}, blocking=True
        )
        assert await commands.get() == {"tp": "req:change-grind-target", "target": 1}
        await ws.send_json({"tp": "evt:status", "gact": False, "gt": True})
        await _async_wait_for_state(hass, grind, STATE_UNAVAILABLE)
        await _async_wait_for_state(hass, by_weight, STATE_UNAVAILABLE)
        await ws.send_json({"tp": "evt:status", "gact": 0, "gt": 1})
        await _async_wait_for_state(hass, grind, "off")
        await _async_wait_for_state(hass, by_weight, "on")

        mode = entity_id("select", "mode_select")
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": mode, "option": "standby"},
            blocking=True,
        )
        assert await commands.get() == {"tp": "req:change-mode", "mode": 0}

        brew = entity_id("button", "brew_start")
        await hass.services.async_call(
            "button", "press", {"entity_id": brew}, blocking=True
        )
        assert await commands.get() == {"tp": "req:process:activate"}
        await ws.send_json({"tp": "evt:brew:confirm", "warn": [{"k": "water", "l": 2}]})
        await _async_wait_for_state(
            hass, entity_id("binary_sensor", "brew_confirm_pending"), "on"
        )
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": entity_id("button", "brew_confirm_cancel")},
            blocking=True,
        )
        assert await commands.get() == {"tp": "req:brew:confirm:cancel"}
        await ws.send_json({"tp": "evt:brew:confirm:cancel"})

        await ws.send_json({"tp": "evt:history-shot-saved", "id": 17})
        shot_entity = entity_id("event", "shot_events")
        async with asyncio.timeout(3):
            while (shot := hass.states.get(shot_entity)) is None or shot.attributes.get(
                "shot_id"
            ) != 17:
                await asyncio.sleep(0.01)
        assert shot.attributes["event_type"] == "shot_saved"

        update = entity_id("update", "display_firmware_update")
        await _async_wait_for_state(hass, update, "on")
        await hass.services.async_call(
            "update", "install", {"entity_id": update}, blocking=True
        )
        assert await commands.get() == {"tp": "req:ota-start", "cp": "display"}
        assert (
            await ready.get() is ws
        )  # The client refreshes OTA settings after starting.

        await ws.send_json({"tp": "evt:status", "ct": 94})
        await _async_wait_for_state(hass, _TEMPERATURE, 94.0)
        await ws.close()
        await _async_wait_for_state(hass, _TEMPERATURE, STATE_UNAVAILABLE)
        assert await closed.get() is ws
        recovered_ws = await ready.get()
        assert recovered_ws is not ws
        await _async_wait_for_state(hass, _TEMPERATURE, 93.0)
        assert (
            registry.async_get_device_by_identifier(identifier, entry.entry_id)
            == device
        )

        assert await hass.config_entries.async_unload(entry.entry_id)
        assert await closed.get() is recovered_ws
        entities.async_update_entity(_PRESSURE, disabled_by=None)
        assert await hass.config_entries.async_setup(entry.entry_id)
        reloaded_ws = await ready.get()
        await _async_wait_for_state(hass, _PRESSURE, 0.0)
        await reloaded_ws.send_json({"tp": "evt:status", "pr": 2.5})
        await _async_wait_for_state(hass, _PRESSURE, 2.5)
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert await closed.get() is reloaded_ws
        await _async_wait_for_state(hass, _PRESSURE, STATE_UNAVAILABLE)
        assert not session.closed
