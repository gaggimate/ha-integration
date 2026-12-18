"""Exercise overlapping commands against a loopback WebSocket without timing sleeps."""

import asyncio
from unittest.mock import patch

from aiohttp import web

from gaggimate_client import (
    GaggiMateConnectionError,
)
from gaggimate_client._state import snapshot
from tests._device import DeviceClient, DeviceTestCase


class ConcurrencyTests(DeviceTestCase):
    """Use received frames as barriers and let each test drive the replies."""

    ws: web.WebSocketResponse

    async def device(self) -> DeviceClient:
        """Expose the current peer and all commands in wire order."""
        self.commands: asyncio.Queue[dict[str, object]] = asyncio.Queue()

        async def stream(ws: web.WebSocketResponse) -> None:
            self.ws = ws
            await ws.send_json({"tp": "evt:status", "m": 1, "sa": False, "gact": 0})
            async for message in ws:
                self.commands.put_nowait(message.json())

        return await self.command_device(stream)

    async def test_reverse_replies_and_wrong_kind(self) -> None:
        """Match identical request kinds by ID and reject a mismatched reply type."""
        client = await self.device()
        async with asyncio.timeout(5), client, asyncio.TaskGroup() as tasks:
            first = tasks.create_task(client.select_profile("a"))
            a = await self.commands.get()
            second = tasks.create_task(client.select_profile("b"))
            b = await self.commands.get()
            self.assertEqual((a["id"], b["id"]), ("a", "b"))
            self.assertNotEqual(a["rid"], b["rid"])
            wrong = {"tp": "res:profiles:list", "rid": a["rid"]}
            await self.ws.send_json(wrong)
            await self.ws.send_json({"tp": "res:profiles:select", "rid": b["rid"]})
            await second
            self.assertEqual((await client.next_event()).payload, wrong)
            self.assertFalse(first.done())
            await self.ws.send_json({"tp": "res:profiles:select", "rid": a["rid"]})
            await first

    async def test_cancel_one_request_and_receive_late_reply(self) -> None:
        """Remove only the cancelled waiter and publish its late reply as an event."""
        client = await self.device()
        async with asyncio.timeout(5), client, asyncio.TaskGroup() as tasks:
            connection = client.connection
            cancelled = tasks.create_task(client.select_profile("a"))
            a = await self.commands.get()
            live = tasks.create_task(client.select_profile("b"))
            b = await self.commands.get()
            cancelled.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await cancelled
            self.assertEqual(set(connection.pending), {b["rid"]})
            late = {"tp": "res:profiles:select", "rid": a["rid"], "error": "late"}
            await self.ws.send_json(late)
            self.assertEqual((await client.next_event()).payload, late)
            self.assertFalse(live.done())
            await self.ws.send_json({"tp": "res:profiles:select", "rid": b["rid"]})
            await live
            self.assertFalse(connection.pending)

    async def test_reply_during_cancellation_cleanup(self) -> None:
        """Route a reply arriving before the cancelled task removes its waiter."""
        client = await self.device()
        async with asyncio.timeout(5), client, asyncio.TaskGroup() as tasks:
            connection = client.connection
            request = tasks.create_task(client.select_profile("a"))
            frame = await self.commands.get()
            reply = {"tp": "res:profiles:select", "rid": frame["rid"]}
            request.cancel()
            client.dispatch_frame(reply)
            with self.assertRaises(asyncio.CancelledError):
                await request
            self.assertFalse(connection.pending)
            self.assertEqual((await client.next_event()).payload, reply)
            self.assertTrue(client.connected)

    async def test_cancel_after_toggle_written(self) -> None:
        """Cancellation during drain must not allow a second toggle on stale status."""
        client = await self.device()
        async with asyncio.timeout(5), client, asyncio.TaskGroup() as tasks:
            await anext(client.snapshots())
            connection = client.connection
            send = connection.websocket.send_json

            async def hold_after_send(message: object) -> None:
                await send(message)
                await asyncio.Event().wait()

            with patch.object(connection.websocket, "send_json", side_effect=hold_after_send):
                toggle = tasks.create_task(client.set_steam_heater(True))
                self.assertEqual(await self.commands.get(), {"tp": "req:steam:toggle"})
                toggle.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await toggle
            self.assertFalse(client.connected)
            with self.assertRaises(GaggiMateConnectionError):
                await client.set_steam_heater(True)
            self.assertTrue(self.commands.empty())

    async def test_disconnect_wakes_waiters_and_reconnect_isolated(self) -> None:
        """Fail all old consumers and keep old replies out of new requests."""
        client = await self.device()
        async with asyncio.timeout(5):
            async with client:
                old = client.connection
                snapshots = client.snapshots()
                await anext(snapshots)
                waiting = asyncio.gather(
                    client.select_profile("a"),
                    client.list_profiles(),
                    client.next_event(),
                    anext(snapshots),
                    anext(client.status_updates()),
                    return_exceptions=True,
                )
                requests = [(await self.commands.get()), (await self.commands.get())]
                ids = {frame["tp"]: frame["rid"] for frame in requests}
                self.assertEqual(set(old.pending), set(ids.values()))
                await self.ws.close()
                for result in await waiting:
                    self.assertIsInstance(result, GaggiMateConnectionError)
                self.assertFalse(old.pending)
                with self.assertRaises(GaggiMateConnectionError):
                    await client.tare_scale()
            async with client, asyncio.TaskGroup() as tasks:
                current = tasks.create_task(client.select_profile("b"))
                request = await self.commands.get()
                stale = {"tp": "res:profiles:select", "rid": ids["req:profiles:select"]}
                await self.ws.send_json(stale)
                self.assertEqual((await client.next_event()).payload, stale)
                self.assertFalse(current.done())
                await self.ws.send_json({"tp": "res:profiles:select", "rid": request["rid"]})
                await current

    async def test_queued_noop_after_reconnect(self) -> None:
        """A queued command must not report success using a dead peer's status."""
        client = await self.device()
        async with asyncio.timeout(5):
            async with client:
                await anext(client.snapshots())
                old = client.connection
                await old.control_lock.acquire()
                queued = asyncio.create_task(client.set_steam_heater(False), eager_start=True)
                self.assertFalse(queued.done())
            async with client:
                await anext(client.snapshots())
                old.control_lock.release()
                with self.assertRaises(GaggiMateConnectionError):
                    await queued
                await client.tare_scale()
                self.assertEqual(await self.commands.get(), {"tp": "req:scale:tare"})

    async def test_cancel_control_owner_and_queued_toggle(self) -> None:
        """Queued cancellation is harmless; interrupting the owner invalidates the stream."""
        client = await self.device()
        async with asyncio.timeout(5), client, asyncio.TaskGroup() as tasks:
            await anext(client.snapshots())
            connection = client.connection
            sending = asyncio.Event()

            async def block_send(message: object) -> None:
                sending.set()
                await asyncio.Event().wait()

            with patch.object(connection.websocket, "send_json", side_effect=block_send):
                owner = tasks.create_task(client.start_firmware_update("display"))
                await sending.wait()
                queued = tasks.create_task(client.set_steam_heater(True), eager_start=True)
                self.assertFalse(queued.done())
                queued.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await queued
                self.assertTrue(client.connected)
                owner.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await owner
            self.assertFalse(snapshot(connection).firmware.updating)
            self.assertFalse(connection.control_lock.locked())
            self.assertFalse(client.connected)
        async with asyncio.timeout(5), client:
            await anext(client.snapshots())
            await asyncio.gather(client.set_steam_heater(True), client.set_steam_heater(True))
            await client.tare_scale()
            self.assertEqual(await self.commands.get(), {"tp": "req:steam:toggle"})
            self.assertEqual(await self.commands.get(), {"tp": "req:scale:tare"})

    async def test_cancel_start_after_progress(self) -> None:
        """Keep confirmed OTA progress when cancellation interrupts the start send."""
        client = await self.device()
        async with asyncio.timeout(5), client, asyncio.TaskGroup() as tasks:
            await anext(client.snapshots())
            connection = client.connection
            send = connection.websocket.send_json

            async def hold_after_send(message: object) -> None:
                await send(message)
                await asyncio.Event().wait()

            with patch.object(connection.websocket, "send_json", side_effect=hold_after_send):
                start = tasks.create_task(client.start_firmware_update("both"))
                self.assertEqual(await self.commands.get(), {"tp": "req:ota-start", "cp": "both"})
                await self.ws.send_json({"tp": "evt:ota-progress", "phase": 2, "progress": 35})
                self.assertEqual((await client.next_event()).kind, "evt:ota-progress")
                start.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await start
            self.assertFalse(client.connected)
            firmware = snapshot(connection).firmware
            self.assertTrue(firmware.updating)
            self.assertEqual((firmware.phase, firmware.progress), (2, 35))
            with self.assertRaises(GaggiMateConnectionError):
                await client.start_firmware_update("controller")
