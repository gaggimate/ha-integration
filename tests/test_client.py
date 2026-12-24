"""Exercise WebSocket lifecycle and request dispatch."""

import asyncio
from contextlib import aclosing

from aiohttp import web
from aiohttp.test_utils import TestServer

from gaggimate_client import (
    GaggiMateClient,
    GaggiMateConnectionError,
    GaggiMateDeviceError,
    GaggiMateTimeoutError,
    MachineStatus,
)
from tests._device import DeviceTestCase


class ClientTests(DeviceTestCase):
    """Exercise WebSocket lifecycle and request dispatch."""

    async def test_reads_partial_updates_and_keeps_shared_session_open(self) -> None:
        """Check that partial updates preserve measurements and closing preserves the session."""

        async def stream(ws: web.WebSocketResponse) -> None:
            for frame in (
                "[]",
                '{"tp":"evt:status","m":1}',
                '{"tp":"evt:status","ct":null}',
                '{"tp":"evt:status","ct":92.4,"pr":8}',
                '{"tp":"evt:status","pr":0}',
                '{"tp":"evt:status","ct":null}',
            ):
                await ws.send_str(frame)

        client = await self.start_device(stream)
        async with client, aclosing(client.status_updates()) as updates:
            self.assertEqual(await anext(updates), MachineStatus(92.4, 8.0))
            self.assertEqual(await anext(updates), MachineStatus(92.4, 0.0))
            self.assertEqual(await anext(updates), MachineStatus(None, 0.0))
        self.assertFalse(self.session.closed)

    async def test_unrelated_frames_do_not_reset_deadline(self) -> None:
        """Enforce the telemetry deadline even while unusable status frames arrive."""

        async def stream(ws: web.WebSocketResponse) -> None:
            for _ in range(10):
                if ws.closed:
                    return
                try:
                    await ws.send_str('{"tp":"evt:status","ct":null}')
                except ConnectionResetError:
                    return
                await asyncio.sleep(0.01)

        client = await self.start_device(stream, status_timeout=0.04)
        async with client, aclosing(client.status_updates()) as updates:
            with self.assertRaises(GaggiMateTimeoutError):
                await anext(updates)
        self.assertFalse(self.session.closed)

    async def test_http_endpoint_without_websocket_is_rejected(self) -> None:
        """Report a failed WebSocket upgrade as a connection error."""

        async def handler(_: web.Request) -> web.Response:
            return web.Response(text="Not a WebSocket")

        app = web.Application()
        app.router.add_get("/ws", handler)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        port = server.make_url("/").explicit_port
        assert port is not None
        client = GaggiMateClient("127.0.0.1", port=port, session=self.session)
        with self.assertRaises(GaggiMateConnectionError):
            async with client:
                self.fail("Unexpected WebSocket connection")
        self.assertFalse(self.session.closed)

    async def test_remote_close_is_reported(self) -> None:
        """Report a remote close instead of silently ending the stream."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_str('{"tp":"evt:status","ct":91}')
            await ws.close()

        client = await self.start_device(stream)
        async with client, aclosing(client.status_updates()) as updates:
            self.assertEqual(await anext(updates), MachineStatus(91.0))
            with self.assertRaises(GaggiMateConnectionError):
                await anext(updates)

    async def test_reopening_does_not_keep_stale_measurements(self) -> None:
        """Start a new connection without reusing the previous snapshot."""
        connections = 0

        async def stream(ws: web.WebSocketResponse) -> None:
            nonlocal connections
            connections += 1
            await ws.send_str(
                '{"tp":"evt:status","ct":91}' if connections == 1 else '{"tp":"evt:status","pr":2}'
            )

        client = await self.start_device(stream)
        async with client, aclosing(client.status_updates()) as updates:
            self.assertEqual(await anext(updates), MachineStatus(91.0))
        async with client, aclosing(client.status_updates()) as updates:
            self.assertEqual(await anext(updates), MachineStatus(pressure_bar=2.0))

    async def test_rejects_concurrent_iterator_and_cancels_pending_read(self) -> None:
        """Prevent concurrent reads and propagate cancellation of a pending read."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_str('{"tp":"evt:status","ct":91}')

        client = await self.start_device(stream)
        async with client, aclosing(client.status_updates()) as updates:
            self.assertEqual(await anext(updates), MachineStatus(91.0))
            async with aclosing(client.status_updates()) as other:
                with self.assertRaises(RuntimeError):
                    await anext(other)

            async def read() -> None:
                await anext(updates)

            reader = asyncio.create_task(read())
            await asyncio.sleep(0)
            reader.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await reader
        self.assertFalse(self.session.closed)

    async def test_dispatches_out_of_order_replies_and_events(self) -> None:
        """Route replies by request ID while reading telemetry and unsolicited events."""

        async def stream(ws: web.WebSocketResponse) -> None:
            first = await ws.receive_json()
            second = await ws.receive_json()
            await ws.send_json({"tp": "evt:status", "ct": 91, "gt": 1})
            await ws.send_json({"tp": "evt:brew:confirm", "warn": []})
            for request in (second, first):
                if request["tp"] == "req:profiles:list":
                    await ws.send_json(
                        {
                            "tp": "res:profiles:list",
                            "rid": request["rid"],
                            "profiles": [{"label": "Default", "id": "default"}],
                        }
                    )
                else:
                    await ws.send_json(
                        {"tp": "res:flush:stop", "rid": request["rid"], "success": False}
                    )

        client = await self.command_device(stream)
        async with client, aclosing(client.status_updates()) as updates:
            profiles, rejected = await asyncio.wait_for(
                asyncio.gather(client.list_profiles(), client.stop_flush(), return_exceptions=True),
                timeout=2,
            )
            self.assertEqual(profiles, {"Default": "default"})
            self.assertIsInstance(rejected, GaggiMateDeviceError)
            self.assertEqual(await anext(updates), MachineStatus(91))
            self.assertEqual(client.status_fields["gt"], 1)
            self.assertEqual((await client.next_event()).kind, "evt:brew:confirm")

    async def test_disconnect_fails_pending_request(self) -> None:
        """Fail a pending request immediately when the WebSocket closes."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.receive_json()
            await ws.close()

        client = await self.command_device(stream)
        async with asyncio.timeout(2), client:
            with self.assertRaises(GaggiMateConnectionError):
                await client.list_profiles()

    async def test_device_identity(self) -> None:
        """Use only the matching identity reply, independent of OTA broadcasts."""
        device_id = "2e5b7c58-65eb-4380-b639-dcd2dfd80f71"
        other = "54a45661-0cd8-4cef-8cca-434fbf1f0b0a"

        async def stream(ws: web.WebSocketResponse) -> None:
            request = await ws.receive_json()
            self.assertEqual(request["tp"], "req:identity")
            rid = request["rid"]
            self.assertIsInstance(rid, str)
            await ws.send_json({"tp": "res:ota-settings", "rid": rid, "deviceId": other})
            await ws.send_json({"tp": "res:identity", "rid": "other", "deviceId": other})
            await ws.send_json({"tp": "res:identity", "rid": rid, "deviceId": device_id.upper()})
            async for _ in ws:
                pass

        client = await self.command_device(stream)
        async with client:
            self.assertEqual(await client.fetch_device_id(), device_id)

    async def test_invalid_identity_is_not_legacy(self) -> None:
        """Reject explicit failures and malformed or missing UUIDs."""

        async def stream(ws: web.WebSocketResponse) -> None:
            async for message in ws:
                await ws.send_json({"tp": "res:identity", "rid": message.json()["rid"], **reply})

        client = await self.command_device(stream)
        replies: list[dict[str, object]] = [
            {"error": "device_identity_unavailable"},
            {},
            {"deviceId": False},
            {"deviceId": "x" * 36},
            {"deviceId": "2e5b7c58-65eb-1380-b639-dcd2dfd80f71"},
        ]
        async with client:
            for reply in replies:
                with self.subTest(reply=reply), self.assertRaises(GaggiMateDeviceError):
                    await client.fetch_device_id()

    async def test_legacy_identity_timeout(self) -> None:
        """Allow silence, but not a late reply for an earlier request or a disconnect."""

        async def stream(ws: web.WebSocketResponse) -> None:
            first = await ws.receive_json()
            second = await ws.receive_json()
            self.assertNotEqual(first["rid"], second["rid"])
            await ws.send_json(
                {
                    "tp": "res:identity",
                    "rid": first["rid"],
                    "deviceId": "2e5b7c58-65eb-4380-b639-dcd2dfd80f71",
                }
            )
            await ws.close()

        client = await self.command_device(stream)
        async with client:
            self.assertIsNone(await client.fetch_device_id())
            self.assertFalse(client.connection.pending)
            with self.assertRaises(GaggiMateConnectionError):
                await client.fetch_device_id()
