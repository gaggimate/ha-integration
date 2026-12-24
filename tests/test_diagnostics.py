"""Exercise optional device and scale diagnostics."""

import asyncio
from contextlib import aclosing

from aiohttp import web

from gaggimate_client import HardwareScaleStatus, ScaleInfo
from tests._device import DeviceTestCase


class DiagnosticsTests(DeviceTestCase):
    """Verify HTTP diagnostics and load-cell snapshot coalescing."""

    async def test_scale_info_filters_unknown_battery(self) -> None:
        """Return supported diagnostics without surfacing saved device identifiers."""

        async def info(_: web.Request) -> web.Response:
            return web.json_response(
                {
                    "connected": True,
                    "name": "Scale",
                    "rssi": -62,
                    "battery": 255,
                    "uuid": "device identifier",
                }
            )

        async def stream(ws: web.WebSocketResponse) -> None:
            async for message in ws:
                self.fail(f"Unexpected command: {message.type}")

        client = await self.command_device(stream, routes=(web.get("/api/scales/info", info),))
        self.assertEqual(await client.fetch_scale_info(), ScaleInfo(True, "Scale", -62, None))

    async def test_hardware_scale_is_not_an_event_and_keeps_latest_sample(self) -> None:
        """Expose the latest two load cells on the normal snapshot cadence only."""

        async def stream(ws: web.WebSocketResponse) -> None:
            for value in (1, 2):
                await ws.send_json(
                    {
                        "tp": "evt:hardware-scale",
                        "c1": value,
                        "c2": 3,
                        "c1v": True,
                        "c2v": False,
                    }
                )
            await ws.send_json({"tp": "evt:status", "sd": True, "hl": False})
            await ws.send_json({"tp": "evt:history-shot-saved", "id": 5})
            async for message in ws:
                self.fail(f"Unexpected command: {message.type}")

        client = await self.command_device(stream)
        async with asyncio.timeout(3), client, aclosing(client.snapshots()) as updates:
            snapshot = await anext(updates)
            self.assertIs(snapshot.sd_card_present, True)
            self.assertIs(snapshot.headless, False)
            self.assertEqual(snapshot.hardware_scale, HardwareScaleStatus(2.0, None, True, False))
            self.assertEqual((await client.next_event()).kind, "evt:history-shot-saved")
