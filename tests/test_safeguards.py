"""Regression tests for command guards and firmware error paths."""

import asyncio
import json
from unittest.mock import patch

from aiohttp import web

from gaggimate_client import (
    GaggiMateConnectionError,
    GaggiMateDeviceError,
    GaggiMateTimeoutError,
)
from tests._device import DeviceClient, DeviceTestCase


class SafeguardTests(DeviceTestCase):
    """Drive status changes through the real WebSocket reader."""

    ws: web.WebSocketResponse

    async def open_device(self, **fields: object) -> DeviceClient:
        """Record all commands and acknowledge receipt without answering requests."""
        self.commands: list[dict[str, object]] = []

        async def stream(ws: web.WebSocketResponse) -> None:
            self.ws = ws
            await ws.send_json({"tp": "evt:status", **fields})
            async for message in ws:
                self.commands.append(message.json())
                await ws.send_json({"tp": "evt:received"})

        client = await self.enterAsyncContext(await self.command_device(stream))
        await asyncio.wait_for(anext(client.snapshots()), 2)
        return client

    async def test_not_ready_blocks_starts_but_not_stop(self) -> None:
        """Include controller diagnostics and leave emergency stops available."""
        client = await self.open_device(sys={"s": "waiting", "m": "Waiting for controller"}, gact=0)
        async with asyncio.timeout(2):
            with self.assertRaisesRegex(GaggiMateDeviceError, "waiting.*Waiting for controller"):
                await client.set_mode(1)
            with self.assertRaises(GaggiMateDeviceError):
                await client.start_brew(ignore_warnings=True)
            with self.assertRaises(GaggiMateDeviceError):
                await client.start_cleaning("backflush")
            with self.assertRaises(GaggiMateDeviceError):
                await client.set_grinding(True)
            await client.stop_brew()
            await client.next_event()
        self.assertEqual(self.commands, [{"tp": "req:process:deactivate"}])

    async def test_grind_is_not_a_competing_process(self) -> None:
        """Allow the grinder's own process but still block OTA."""
        client = await self.open_device(gact=0, process={"a": 1, "s": "grind"})
        await client.set_grinding(True)
        await asyncio.wait_for(client.next_event(), 2)
        self.assertEqual(self.commands, [{"tp": "req:grind:activate"}])
        with self.assertRaises(GaggiMateDeviceError):
            await client.start_firmware_update("display")

    async def test_stop_never_deactivates_a_competing_process(self) -> None:
        """Only stop once telemetry clears the unidentified active process."""
        client = await self.open_device(gact=1, process={"a": 1})
        await client.set_grinding(False)
        await self.ws.send_json({"tp": "evt:status", "process": None, "sys": {"s": "waiting"}})
        await self.ws.send_json({"tp": "evt:sync"})
        await asyncio.wait_for(client.next_event(), 2)
        await client.set_grinding(False)
        await asyncio.wait_for(client.next_event(), 2)
        self.assertEqual(self.commands, [{"tp": "req:grind:deactivate"}])

    async def test_invalid_process_is_not_idle(self) -> None:
        """Do not treat malformed process telemetry as permission to act."""
        client = await self.open_device(gact=0, process={"a": "1", "s": "brew"})
        with self.assertRaises(GaggiMateDeviceError):
            await client.set_grinding(True)
        with self.assertRaises(GaggiMateDeviceError):
            await client.start_firmware_update("both")
        await self.ws.send_json({"tp": "evt:status", "gact": 1, "process": []})
        await self.ws.send_json({"tp": "evt:sync"})
        await asyncio.wait_for(client.next_event(), 2)
        with self.assertRaises(GaggiMateDeviceError):
            await client.set_grinding(False)
        self.assertEqual(self.commands, [])

    async def test_flags_require_wire_types(self) -> None:
        """False and 0.0 both compare equal to the integer zero in Python."""
        client = await self.open_device(gact=False, gt=0.0, gtd=20000)
        with self.assertRaises(GaggiMateDeviceError):
            await client.start_firmware_update("controller")
        with self.assertRaises(GaggiMateDeviceError):
            await client.set_grind_target("duration", 20)
        self.assertEqual(self.commands, [])

    async def test_ota_rollback_preserves_prior_watchdog(self) -> None:
        """Failed and cancelled retries must not erase the previous grace period."""
        client = await self.open_device(gact=0)
        connection = client.connection
        connection.update_phase = 5
        connection.update_pending_until = asyncio.get_running_loop().time() - 1
        connection.update_grace_until = asyncio.get_running_loop().time() + 40
        previous_pending = connection.update_pending_until
        previous_grace = connection.update_grace_until
        for error, expected in (
            (OSError(), GaggiMateConnectionError),
            (asyncio.CancelledError(), asyncio.CancelledError),
        ):
            with (
                patch.object(connection.websocket, "send_json", side_effect=error),
                self.assertRaises(expected),
            ):
                await client.start_firmware_update("both")
            self.assertEqual(connection.update_pending_until, previous_pending)
            self.assertEqual(connection.update_grace_until, previous_grace)
            self.assertEqual(connection.update_phase, 5)
        self.assertFalse((await anext(client.snapshots())).firmware.updating)

    async def test_ota_retry_clears_failed_run_and_releases_grace(self) -> None:
        """Clear the previous failure and honor idle settings after a silent retry."""
        client = await self.open_device(gact=0)
        connection = client.connection
        async with asyncio.timeout(2):
            await self.ws.send_json({"tp": "evt:ota-progress", "phase": 5})
            await client.next_event()
            self.assertEqual(connection.update_phase, 5)
            await client.start_firmware_update("display")
            retry = (await anext(client.snapshots())).firmware
            self.assertTrue(retry.updating)
            self.assertIsNone(retry.phase)
            self.assertIsNone(retry.progress)
            connection.update_pending_until = 0
            await self.ws.send_json({"tp": "res:ota-settings", "updating": False})
            while (await client.next_event()).kind != "res:ota-settings":
                pass
            self.assertEqual(connection.update_grace_until, 0)
            self.assertFalse((await anext(client.snapshots())).firmware.updating)

    async def test_silent_ota_extends_already_waiting_watchdog(self) -> None:
        """A start without a reply must wake existing snapshot consumers."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "gact": 0})
            async for _ in ws:
                pass

        client = await self.start_device(stream, status_timeout=0.1)
        async with asyncio.timeout(2), client:
            snapshots = client.snapshots()
            await anext(snapshots)
            waiting = asyncio.create_task(anext(snapshots))
            await asyncio.sleep(0)
            await client.start_firmware_update("both")
            await asyncio.sleep(0.15)
            self.assertTrue((await waiting).firmware.updating)
            with self.assertRaises(GaggiMateDeviceError):
                await client.check_for_updates("nightly")
            with self.assertRaises(GaggiMateDeviceError):
                await client.start_firmware_update("controller")

    async def test_terminal_then_external_update(self) -> None:
        """Ignore malformed phases and reset a failed run on external start."""
        client = await self.open_device(gact=0)
        async with asyncio.timeout(2):
            for phase in (1, 2, 3, True, 6):
                await self.ws.send_json({"tp": "evt:ota-progress", "phase": phase, "progress": -5})
                await client.next_event()
            flashing = (await anext(client.snapshots())).firmware
            self.assertEqual((flashing.phase, flashing.progress), (3, 0))
            await self.ws.send_json({"tp": "evt:ota-progress", "phase": 5})
            await client.next_event()
            failed = (await anext(client.snapshots())).firmware
            self.assertFalse(failed.updating or failed.flashed)
            self.assertIsNone(failed.progress)
            await self.ws.send_json({"tp": "res:ota-settings", "updating": True})
            await client.next_event()
            external = (await anext(client.snapshots())).firmware
            self.assertTrue(external.updating)
            self.assertIsNone(external.phase)
            with self.assertRaises(GaggiMateDeviceError):
                await client.set_update_channel("latest")

    async def test_wrong_response_cannot_acknowledge_delete(self) -> None:
        """An unrelated success with the same rid must not hide a rejection."""

        async def stream(ws: web.WebSocketResponse) -> None:
            request = await ws.receive_json()
            await ws.send_json({"tp": "res:flush:start", "rid": request["rid"], "success": True})
            await ws.send_json({"tp": "res:history:delete", "rid": request["rid"], "error": "busy"})

        client = await self.command_device(stream)
        async with asyncio.timeout(2), client:
            with self.assertRaisesRegex(GaggiMateDeviceError, "busy"):
                await client.delete_history_item(42)
            self.assertEqual((await client.next_event()).kind, "res:flush:start")

    async def test_failed_responses_preserve_metadata(self) -> None:
        """Keep the last valid profiles and OTA interlock after negative replies."""
        client = await self.open_device(gact=0)
        async with asyncio.timeout(2):
            frames: tuple[dict[str, object], ...] = (
                {"tp": "res:profiles:list", "profiles": [{"id": "p", "label": "Coffee"}]},
                {"tp": "res:ota-settings", "updating": True},
                {"tp": "res:profiles:list", "profiles": [], "success": False},
                {"tp": "res:ota-settings", "updating": False, "success": False},
            )
            for frame in frames:
                await self.ws.send_json(frame)
                await client.next_event()
            snapshot = await anext(client.snapshots())
            self.assertEqual(snapshot.profiles, {"Coffee": "p"})
            self.assertTrue(snapshot.firmware.updating)

    async def test_late_reply_after_timeout(self) -> None:
        """Route a late acknowledgement as an event, never to the next request."""
        client = await self.open_device(m=1)
        async with asyncio.timeout(2):
            with (
                patch("gaggimate_client._transport._REQUEST_TIMEOUT", 0.05),
                self.assertRaises(GaggiMateTimeoutError),
            ):
                await client.stop_flush()
            await client.next_event()
            retry = asyncio.create_task(client.stop_flush())
            await client.next_event()
            first, second = self.commands
            self.assertNotEqual(first["rid"], second["rid"])
            await self.ws.send_json({"tp": "res:flush:stop", "rid": first["rid"], "success": True})
            self.assertEqual((await client.next_event()).payload["rid"], first["rid"])
            await self.ws.send_json(
                {"tp": "res:flush:stop", "rid": second["rid"], "success": False}
            )
            with self.assertRaises(GaggiMateDeviceError):
                await retry

    async def test_warning_override_requires_boolean(self) -> None:
        """Never turn a truthy configuration string into a warning bypass."""
        client = await self.open_device(m=1)
        options = json.loads('{"ignore_warnings": "false"}')
        with self.assertRaises(ValueError):
            await client.start_brew(ignore_warnings=options["ignore_warnings"])
        await client.start_brew()
        await asyncio.wait_for(client.next_event(), 2)
        self.assertEqual(self.commands, [{"tp": "req:process:activate"}])
