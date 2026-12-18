"""Exercise binary and legacy shot history."""

import asyncio
from collections.abc import Sequence
from struct import pack

from aiohttp import ClientSession, web

from gaggimate_client import (
    GaggiMateDeviceError,
    ShotRecord,
)
from gaggimate_client._history import parse_legacy_history
from tests._device import DeviceTestCase


class HistoryTests(DeviceTestCase):
    """Exercise binary and legacy shot history."""

    async def asyncSetUp(self) -> None:
        """Use a caller-owned session that raises on HTTP errors by default."""
        self.session = ClientSession(raise_for_status=True)
        self.addAsyncCleanup(self.session.close)

    async def test_binary_history_excludes_deleted_entries(self) -> None:
        """Decode the binary index without requesting or deleting shots over WebSocket."""
        index = pack("<4sHHI20x", b"SIDX", 1, 128, 2)
        index += pack("<III2xBB112x", 1, 90, 12000, 4, 1)
        index += pack("<III2xBB112x", 2, 91, 12000, 0, 2)

        async def stream(ws: web.WebSocketResponse) -> None:
            async for message in ws:
                self.fail(f"Unexpected WebSocket message: {message.type}")

        client = await self.command_device(stream, index=index)
        async with client:
            self.assertEqual(await client.fetch_history(), [ShotRecord(1, 90, 12000, 4, 1)])

    def test_negative_legacy_metadata(self) -> None:
        """Reject negative numbers before interpreting deletion flags."""
        for field in ("timestamp", "duration", "rating", "flags"):
            with self.subTest(field=field), self.assertRaises(GaggiMateDeviceError):
                parse_legacy_history([{"id": 1, field: -1}])

    async def test_legacy_history_on_http_not_found(self) -> None:
        """Fall back to the legacy WebSocket list when the binary index is absent."""

        async def stream(ws: web.WebSocketResponse) -> None:
            request = await ws.receive_json()
            self.assertEqual(request["tp"], "req:history:list")
            await ws.send_json(
                {
                    "tp": "res:history:list",
                    "rid": request["rid"],
                    "history": [{"id": "20240101-0001", "timestamp": 10}],
                }
            )

        client = await self.command_device(stream)
        async with client:
            expected = [ShotRecord("20240101-0001", 10, 0, 0, 0)]
            self.assertEqual(await client.fetch_history(), expected)

    async def test_invalid_binary_history_does_not_fall_back(self) -> None:
        """Fail on malformed binary history rather than silently using the legacy API."""

        async def stream(ws: web.WebSocketResponse) -> None:
            async for message in ws:
                self.fail(f"Unexpected command: {message.type}")

        client = await self.command_device(stream, index=b"broken")
        async with asyncio.timeout(2), client:
            with self.assertRaises(GaggiMateDeviceError):
                await client.fetch_history()

    async def test_notes_require_an_explicit_result(self) -> None:
        """Never interpret an incomplete reply as permission to trim a shot."""

        async def stream(ws: web.WebSocketResponse) -> None:
            replies: list[dict[str, object]] = [{}, {"notes": None}, {"notes": {}}]
            for payload in replies:
                request = await ws.receive_json()
                self.assertEqual(request["tp"], "req:history:notes:get")
                self.assertEqual(request["id"], "007")
                await ws.send_json(
                    {"tp": "res:history:notes:get", "rid": request["rid"], **payload}
                )

        client = await self.command_device(stream)
        async with client, asyncio.timeout(2):
            for _ in range(2):
                with self.assertRaises(GaggiMateDeviceError):
                    await client.get_history_notes("007")
            self.assertEqual(await client.get_history_notes("007"), {})

    async def test_invalid_recent_limits(self) -> None:
        """Reject invalid limits before making a device request."""
        client = await self.command_device(self._no_commands)
        for limit in (True, 0, 51):
            with self.assertRaises(ValueError):
                await client.fetch_recent_shots(limit)

    async def _no_commands(self, ws: web.WebSocketResponse) -> None:
        self.fail("Invalid limits must not open a connection")

    async def test_delete_uses_exact_legacy_id(self) -> None:
        """Pass an opaque legacy ID to the firmware unchanged."""

        async def stream(ws: web.WebSocketResponse) -> None:
            request = await ws.receive_json()
            self.assertEqual(request["tp"], "req:history:delete")
            self.assertEqual(request["id"], "20240101-0001")
            await ws.send_json({"tp": "res:history:delete", "rid": request["rid"]})

        client = await self.command_device(stream)
        async with client:
            await asyncio.wait_for(client.delete_history_item("20240101-0001"), 2)

    async def test_recent_shots_include_aggregates(self) -> None:
        """Use the lightweight recent index and decode its documented units."""
        index = pack("<4sHHI20x", b"SIDX", 1, 128, 1) + pack(
            "<IIIHBB32s48sHHH26x",
            5,
            90,
            12000,
            365,
            4,
            1,
            b"profile",
            b"Espresso",
            932,
            91,
            123,
        )

        async def recent(request: web.Request) -> web.Response:
            self.assertEqual(request.query.get("limit"), "1")
            return web.Response(body=index)

        async def stream(ws: web.WebSocketResponse) -> None:
            async for message in ws:
                self.fail(f"Unexpected command: {message.type}")

        client = await self.command_device(
            stream, routes=(web.get("/api/history/recent.bin", recent),)
        )
        expected = ShotRecord(5, 90, 12000, 4, 1, 36.5, "profile", "Espresso", 93.2, 9.1, 1.23)
        self.assertEqual(await client.fetch_recent_shots(1), [expected])

    async def test_recent_revisions_match_full_index(self) -> None:
        """Resolve updated and deleted records consistently in either wire direction."""
        entries = [
            pack("<III2xBB112x", 1, 900, 12000, 1, 1),
            pack("<III2xBB112x", 2, 91, 12500, 0, 1),
            pack("<III2xBB112x", 3, 92, 13000, 0, 1),
            pack("<III2xBB112x", 1, 900, 12000, 4, 1),
            pack("<III2xBB112x", 3, 92, 13000, 0, 2),
        ]
        header = pack("<4sHHI20x", b"SIDX", 1, 128, len(entries))

        async def recent(request: web.Request) -> web.Response:
            return web.Response(body=header + b"".join(reversed(entries)))

        async def stream(ws: web.WebSocketResponse) -> None:
            async for message in ws:
                self.fail(f"Unexpected command: {message.type}")

        expected = [ShotRecord(2, 91, 12500, 0, 1), ShotRecord(1, 900, 12000, 4, 1)]
        for routes in ((), (web.get("/api/history/recent.bin", recent),)):
            client = await self.command_device(
                stream, index=header + b"".join(entries), routes=routes
            )
            self.assertEqual(await client.fetch_recent_shots(), expected)

    async def test_recent_shots_fall_back_to_full_index(self) -> None:
        """Use the newest record from the full index after a recent-endpoint 404."""
        index = pack("<4sHHI20x", b"SIDX", 1, 128, 3)
        index += pack("<III2xBB112x", 1, 900, 12000, 4, 1)
        index += pack("<III2xBB112x", 2, 91, 12500, 0, 1)
        index += pack("<III2xBB112x", 3, 92, 13000, 0, 2)

        async def stream(ws: web.WebSocketResponse) -> None:
            async for message in ws:
                self.fail(f"Unexpected command: {message.type}")

        client = await self.command_device(stream, index=index)
        async with client:
            self.assertEqual(await client.fetch_recent_shots(1), [ShotRecord(2, 91, 12500, 0, 1)])

    async def test_recent_http_errors_do_not_fall_back(self) -> None:
        """Reject non-404 errors, redirects, oversized and malformed responses."""
        cases = (
            (503, b"", "HTTP 503"),
            (302, b"", "HTTP 302"),
            (200, b"x" * (32 + 128 * 50 + 1), "too large"),
            (200, b"broken", "header is truncated"),
        )
        for status, body, error in cases:
            with self.subTest(error=error):

                async def recent(
                    _: web.Request, *, status: int = status, body: bytes = body
                ) -> web.Response:
                    return web.Response(
                        status=status, body=body, headers={"Location": "/api/history/index.bin"}
                    )

                async def stream(ws: web.WebSocketResponse) -> None:
                    async for message in ws:
                        self.fail(f"Unexpected command: {message.type}")

                index = pack("<4sHHI20x", b"SIDX", 1, 128, 0)
                client = await self.command_device(
                    stream, index=index, routes=(web.get("/api/history/recent.bin", recent),)
                )
                with self.assertRaisesRegex(GaggiMateDeviceError, error):
                    await client.fetch_recent_shots()

    async def test_recent_legacy_ordering(self) -> None:
        """Use numeric IDs when possible and stable timestamp order for opaque IDs."""
        cases: tuple[tuple[Sequence[tuple[int | str, int]], list[int | str]], ...] = (
            ([("0009", 900), (10, 91)], [10, "0009"]),
            ([("a", 12), ("z", 12), ("older", 10)], ["a", "z", "older"]),
        )
        for entries, expected in cases:
            with self.subTest(expected=expected):

                async def stream(
                    ws: web.WebSocketResponse,
                    *,
                    entries: Sequence[tuple[int | str, int]] = entries,
                ) -> None:
                    request = await ws.receive_json()
                    self.assertEqual(request["tp"], "req:history:list")
                    await ws.send_json(
                        {
                            "tp": "res:history:list",
                            "rid": request["rid"],
                            "history": [
                                {"id": identifier, "timestamp": timestamp}
                                for identifier, timestamp in entries
                            ],
                        }
                    )

                client = await self.command_device(stream)
                async with client:
                    self.assertEqual(
                        [shot.id for shot in await client.fetch_recent_shots()], expected
                    )
