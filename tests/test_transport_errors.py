"""Transport lifecycle, malformed input, request failures and OTA refreshes."""

import asyncio
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import (
    ClientConnectorDNSError,
    ClientConnectorError,
    ClientError,
    WSMessage,
    WSMsgType,
    WSServerHandshakeError,
    web,
)

from gaggimate_client import (
    GaggiMateClient,
    GaggiMateConnectionError,
    GaggiMateDeviceError,
    GaggiMateTimeoutError,
)
from tests._device import DeviceTestCase


async def silent(ws: web.WebSocketResponse) -> None:
    """Stay connected without publishing telemetry."""
    async for _ in ws:
        pass


class TransportErrorTests(DeviceTestCase):
    """Test observable errors and recovery using a caller-owned session."""

    def test_endpoint_validation(self) -> None:
        """Reject malformed endpoints and unbounded timeouts before connecting."""
        for host in (" ", "ws://machine", "a b", "user@machine", "host?query"):
            with self.assertRaisesRegex(ValueError, "Host"):
                GaggiMateClient(host, session=self.session)
        for port in (0, True, 65536):
            with self.assertRaisesRegex(ValueError, "Port"):
                GaggiMateClient("machine", port=port, session=self.session)
        for timeout in (0, -1, float("nan"), float("inf")):
            with self.assertRaisesRegex(ValueError, "Timeouts"):
                GaggiMateClient("machine", status_timeout=timeout, session=self.session)

    async def test_connect_errors_identify_failure_stage(self) -> None:
        """Preserve the aiohttp cause without including potentially sensitive URLs."""
        client = GaggiMateClient("machine", session=self.session)
        for cause, message in (
            (ClientConnectorDNSError(Mock(), OSError("dns")), "resolve"),
            (ClientConnectorError(Mock(), OSError("refused")), "establish"),
            (WSServerHandshakeError(Mock(), (), status=404), "HTTP 404"),
            (OSError("offline"), "Could not connect"),
        ):
            with (
                self.subTest(message=message),
                patch.object(self.session, "ws_connect", side_effect=cause),
                self.assertRaisesRegex(GaggiMateConnectionError, message) as caught,
            ):
                await client.__aenter__()
            self.assertIs(caught.exception.__cause__, cause)

    async def test_connect_timeout_retry_and_double_open(self) -> None:
        """A failed handshake releases the opening guard but an active client does not."""
        client = await self.start_device(silent)
        self.assertEqual(client.connection_generation, 0)
        self.assertFalse(client.connected)
        with (
            patch.object(self.session, "ws_connect", side_effect=TimeoutError),
            self.assertRaisesRegex(GaggiMateTimeoutError, "connecting") as caught,
        ):
            await client.__aenter__()
        self.assertIsInstance(caught.exception.__cause__, TimeoutError)
        self.assertEqual(client.connection_generation, 0)
        self.assertFalse(client.connected)
        async with client:
            self.assertTrue(client.connected)
            self.assertEqual(client.connection_generation, 1)
            with self.assertRaisesRegex(RuntimeError, "active connection"):
                await client.__aenter__()
            with self.assertRaisesRegex(GaggiMateDeviceError, "missing or stale"):
                await client.start_brew()
        self.assertFalse(client.connected)
        self.assertEqual(client.connection_generation, 1)
        async with client:
            self.assertTrue(client.connected)
            self.assertEqual(client.connection_generation, 2)
        await client.__aexit__(None, None, None)
        self.assertFalse(self.session.closed)
        with self.assertRaises(GaggiMateConnectionError):
            await client.next_event()
        with self.assertRaises(GaggiMateConnectionError):
            await client.fetch_update_settings()

    async def test_close_timeout_preserves_original_failure(self) -> None:
        """A slow close must not mask a caller error or close its shared session."""
        client = await self.start_device(silent)

        async def fail_while_connected() -> None:
            async with client:
                socket = client.connection.websocket
                close = socket.close

                async def delayed_close() -> None:
                    await close()
                    raise TimeoutError

                self.enterContext(patch.object(socket, "close", delayed_close))
                raise RuntimeError("caller failed")

        async with asyncio.timeout(2):
            with self.assertRaisesRegex(RuntimeError, "caller failed"):
                await fail_while_connected()
        self.assertFalse(client.connected)
        self.assertFalse(self.session.closed)

    async def test_snapshot_timeout_and_stale_status(self) -> None:
        """Check both the waiting deadline and stale data at iterator creation."""
        client = await self.start_device(silent, status_timeout=0.03)
        async with asyncio.timeout(2), client:
            snapshots = client.snapshots()
            with self.assertRaisesRegex(GaggiMateTimeoutError, "status"):
                await anext(snapshots)

        async def once(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "m": 1})
            await silent(ws)

        client = await self.start_device(once, status_timeout=0.05)
        async with asyncio.timeout(2), client:
            await anext(client.snapshots())
            await asyncio.sleep(0.08)
            snapshots = client.snapshots()
            with self.assertRaisesRegex(GaggiMateTimeoutError, "status"):
                await anext(snapshots)
            with self.assertRaisesRegex(GaggiMateDeviceError, "stale"):
                await client.set_mode(0)

    async def test_reader_failure_reaches_waiting_consumers(self) -> None:
        """Translate both aiohttp error messages and raised receive errors."""
        client = await self.start_device(silent)
        failure = ClientError("reader failed")
        release = asyncio.Event()

        async def receive_error() -> WSMessage:
            await release.wait()
            return WSMessage(WSMsgType.ERROR, failure, None)

        async def raise_error() -> WSMessage:
            await release.wait()
            raise failure

        for receive in (receive_error, raise_error):
            release.clear()

            async with asyncio.timeout(2), client:
                connection = client.connection
                with (
                    patch.object(connection.websocket, "receive", side_effect=receive),
                    patch.object(connection.websocket, "exception", return_value=failure),
                ):
                    snapshots = asyncio.create_task(anext(client.snapshots()))
                    events = asyncio.create_task(client.next_event())
                    await asyncio.sleep(0)
                    release.set()
                    for task in (snapshots, events):
                        with self.assertRaises(GaggiMateConnectionError) as caught:
                            await task
                        self.assertIs(caught.exception.__cause__, failure)
                    with self.assertRaisesRegex(GaggiMateConnectionError, "no longer active"):
                        await client.send_frame(connection, {"tp": "req:scale:tare"})

    async def test_stalled_write_invalidates_stream_without_retry(self) -> None:
        """Both direct and acknowledged commands fail when delivery is uncertain."""
        client = await self.start_device(silent)

        async def stall(_: object) -> None:
            await asyncio.Event().wait()

        for command in (client.tare_scale, client.stop_flush):
            async with asyncio.timeout(2), client:
                connection = client.connection
                with (
                    patch("gaggimate_client._transport._SEND_TIMEOUT", 0.02),
                    patch.object(connection.websocket, "send_json", side_effect=stall) as send,
                ):
                    waiter = asyncio.create_task(client.next_event())
                    with self.assertRaisesRegex(GaggiMateTimeoutError, "delivery unknown"):
                        await command()
                    with self.assertRaises(GaggiMateTimeoutError):
                        await waiter
                    with self.assertRaises(GaggiMateConnectionError):
                        await client.tare_scale()
                    send.assert_awaited_once()
                self.assertFalse(connection.pending)
        self.assertFalse(self.session.closed)

    async def test_write_timeout_discards_buffers_and_stops_reader(self) -> None:
        """Do not deliver queued or subsequent data after uncertain delivery."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:tick"})
            await ws.send_json({"tp": "evt:status", "ct": 91})
            await silent(ws)

        client = await self.start_device(stream)
        async with asyncio.timeout(2), client:
            connection = client.connection
            await anext(client.snapshots())
            self.assertTrue(connection.updates)
            self.assertFalse(connection.events.empty())
            with (
                patch.object(connection.websocket, "send_json", side_effect=TimeoutError),
                self.assertRaises(GaggiMateTimeoutError),
            ):
                await client.tare_scale()
            self.assertFalse(client.connected)
            self.assertEqual(client.connection_generation, 1)
            updates = client.status_updates()
            with self.assertRaises(GaggiMateTimeoutError):
                await anext(updates)
            with self.assertRaises(GaggiMateTimeoutError):
                await client.next_event()
            await connection.events.join()
            assert connection.reader is not None
            await asyncio.gather(connection.reader, return_exceptions=True)
            self.assertTrue(connection.reader.cancelled())

    async def test_peer_close_preserves_buffers(self) -> None:
        """Report disconnection immediately but allow draining a clean peer close."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:tick"})
            await ws.send_json({"tp": "evt:status", "ct": 91})
            await ws.close()

        client = await self.start_device(stream)
        async with asyncio.timeout(2), client:
            connection = client.connection
            assert connection.reader is not None
            await connection.reader
            self.assertFalse(client.connected)
            self.assertEqual((await client.next_event()).kind, "evt:tick")
            updates = client.status_updates()
            self.assertEqual((await anext(updates)).temperature_c, 91)
            with self.assertRaises(GaggiMateConnectionError):
                await anext(updates)
            with self.assertRaises(GaggiMateConnectionError):
                await client.next_event()

    async def test_failed_request_send_cleans_up_and_allows_retry(self) -> None:
        """A write failure before waiting must not leave a pending request."""

        async def stream(ws: web.WebSocketResponse) -> None:
            request = await ws.receive_json()
            await ws.send_json({"tp": "res:flush:stop", "rid": request["rid"], "success": True})
            await silent(ws)

        client = await self.command_device(stream)
        async with asyncio.timeout(2), client:
            connection = client.connection
            with (
                patch.object(connection.websocket, "send_json", side_effect=OSError("send failed")),
                self.assertRaisesRegex(GaggiMateConnectionError, "Could not send"),
            ):
                await client.stop_flush()
            self.assertFalse(connection.pending)
            await client.stop_flush()
            self.assertFalse(connection.pending)

    async def test_event_overflow_and_confirmation_cancellation(self) -> None:
        """Discard oldest events only and keep the latest confirmation state."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": []})
            await ws.send_json({"tp": "unknown"})
            await ws.send_json({"tp": "evt:brew:confirm", "warn": []})
            for index in range(65):
                await ws.send_json({"tp": "evt:tick", "i": index})
            await ws.send_json({"tp": "evt:brew:confirm:cancel"})
            await ws.send_json({"tp": "evt:status", "m": 1})
            await silent(ws)

        client = await self.start_device(stream)
        async with asyncio.timeout(2), client:
            self.assertIsNone((await anext(client.snapshots())).brew_confirmation)
            indices = [(await client.next_event()).payload["i"] for _ in range(63)]
            self.assertEqual(indices, list(range(2, 65)))
            self.assertEqual((await client.next_event()).kind, "evt:brew:confirm:cancel")

    async def test_refresh_coalesces_and_recovers_after_send_error(self) -> None:
        """Rapid availability changes share one refresh; a later change retries it."""

        async def initial(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "up": False})
            await silent(ws)

        client = await self.start_device(initial)
        async with asyncio.timeout(2), client:
            await anext(client.snapshots())
            connection = client.connection
            send = AsyncMock(side_effect=[OSError("reboot"), None])
            with (
                patch("gaggimate_client._transport._OTA_REFRESH_DELAY", 0),
                patch.object(connection.websocket, "send_json", send),
            ):
                for up in (True, False, True):
                    client.dispatch_frame({"tp": "evt:status", "up": up})
                first = connection.update_refresh
                assert first is not None
                await first
                send.assert_awaited_once_with({"tp": "req:ota-settings"})
                client.dispatch_frame({"tp": "evt:status", "up": False})
                second = connection.update_refresh
                assert second is not None
                await second
                self.assertEqual(send.await_count, 2)
                self.assertFalse(connection.failure)
