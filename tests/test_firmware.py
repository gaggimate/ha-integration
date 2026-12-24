"""Exercise firmware update state on a loopback device."""

import asyncio
from contextlib import aclosing

from aiohttp import web

from gaggimate_client import GaggiMateConnectionError, GaggiMateDeviceError
from tests._device import DeviceTestCase


class FirmwareTests(DeviceTestCase):
    """Verify update state used by an integration adapter."""

    async def test_flashing_and_finished_state(self) -> None:
        """Distinguish a completed flash from normal telemetry after the update."""
        start = asyncio.Event()
        finish = asyncio.Event()
        resume = asyncio.Event()

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "ct": 91, "gact": 0})
            await start.wait()
            await ws.send_json({"tp": "evt:ota-progress", "phase": 1, "progress": 40})
            await finish.wait()
            await ws.send_json({"tp": "evt:ota-progress", "phase": 4, "progress": 0})
            await resume.wait()
            await ws.send_json({"tp": "evt:status", "ct": 92})
            async for _ in ws:
                pass

        client = await self.command_device(stream)
        try:
            async with client, aclosing(client.snapshots()) as updates:
                initial = await asyncio.wait_for(anext(updates), 2)
                self.assertFalse(initial.firmware.updating)
                start.set()
                flashing = await asyncio.wait_for(anext(updates), 2)
                self.assertTrue(flashing.firmware.flashed)
                self.assertEqual(flashing.firmware.progress, 40)
                finish.set()
                completed = await asyncio.wait_for(anext(updates), 2)
                self.assertEqual(completed.firmware.progress, 100)
                self.assertTrue(completed.firmware.updating)
                resume.set()
                normal = await asyncio.wait_for(anext(updates), 2)
                self.assertFalse(normal.firmware.updating)
                self.assertFalse(normal.firmware.flashed)
        finally:
            start.set()
            finish.set()
            resume.set()

    async def test_exposes_typed_firmware_metadata(self) -> None:
        """Decode the metadata response and ignore invalid or empty values."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "ct": 91})
            self.assertEqual(await ws.receive_json(), {"tp": "req:ota-settings"})
            await ws.send_json(
                {
                    "tp": "res:ota-settings",
                    "hardware": " GaggiMate Pro Rev 1.0 ",
                    "displayVersion": "v1.10.0",
                    "controllerVersion": 0,
                }
            )
            async for _ in ws:
                pass

        client = await self.command_device(stream)
        async with asyncio.timeout(3), client, aclosing(client.snapshots()) as updates:
            initial = await anext(updates)
            self.assertIsNone(initial.firmware.hardware_model)
            await client.fetch_update_settings()
            info = (await anext(updates)).firmware
            self.assertEqual(info.hardware_model, "GaggiMate Pro Rev 1.0")
            self.assertEqual(info.display_version, "v1.10.0")
            self.assertIsNone(info.controller_version)

    async def test_primes_metadata_and_changes_update_channel(self) -> None:
        """Request initial metadata and send the documented channel update fields."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "sys": {"s": "waiting"}})
            async for message in ws:
                request = message.json()
                if request["tp"] == "req:profiles:list":
                    await ws.send_json(
                        {
                            "tp": "res:profiles:list",
                            "rid": request["rid"],
                            "profiles": [{"id": "default", "label": "Default"}],
                        }
                    )
                else:
                    self.assertEqual(request["tp"], "req:ota-settings")
                    if request.get("update"):
                        self.assertEqual(request["channel"], "nightly")
                    await ws.send_json(
                        {"tp": "res:ota-settings", "channel": request.get("channel", "latest")}
                    )

        client = await self.command_device(stream)
        async with asyncio.timeout(3), client, aclosing(client.snapshots()) as updates:
            await client.prime_metadata()
            self.assertEqual((await client.next_event()).payload["channel"], "latest")
            self.assertEqual((await anext(updates)).profiles, {"Default": "default"})
            await client.set_update_channel("nightly")
            self.assertEqual((await client.next_event()).payload["channel"], "nightly")

    async def test_device_identity(self) -> None:
        """Normalize v4 IDs, distinguish legacy replies and reject corrupt identities."""
        device_id = "2e5b7c58-65eb-4380-b639-dcd2dfd80f71"

        async def stream(ws: web.WebSocketResponse) -> None:
            self.assertEqual(await ws.receive_json(), {"tp": "req:ota-settings"})
            await ws.send_json({"tp": "res:ota-settings", **settings})
            async for _ in ws:
                pass

        client = await self.command_device(stream)
        settings: dict[str, object] = {"deviceId": device_id.upper()}
        async with client:
            self.assertEqual(await client.fetch_device_id(), device_id)
        settings = {}
        async with client:
            self.assertIsNone(await client.fetch_device_id())
        for invalid in (False, "x" * 36, device_id.replace("4380", "1380")):
            settings = {"deviceId": invalid}
            async with client:
                with self.assertRaises(GaggiMateDeviceError):
                    await client.fetch_device_id()

    async def test_device_id_does_not_reuse_previous_reply(self) -> None:
        """Never return cached settings after a silent or disconnected probe."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.receive_json()
            await ws.send_json(
                {"tp": "res:ota-settings", "deviceId": "2e5b7c58-65eb-4380-b639-dcd2dfd80f71"}
            )
            await ws.receive_json()
            await ws.receive_json()
            await ws.close()

        client = await self.command_device(stream)
        async with client:
            self.assertIsNotNone(await client.fetch_device_id())
            self.assertIsNone(await client.fetch_device_id())
            with self.assertRaises(GaggiMateConnectionError):
                await client.fetch_device_id()
