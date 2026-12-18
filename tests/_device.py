"""Shared fake WebSocket and HTTP device fixtures."""

import unittest
from collections.abc import Awaitable, Callable

from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from gaggimate_client import GaggiMateClient
from gaggimate_client._state import Connection


class DeviceClient(GaggiMateClient):
    """Expose transport hooks for deterministic loopback tests."""

    @property
    def connection(self) -> Connection:
        """Capture the active connection, including across reconnects."""
        return self._require_connection()

    def dispatch_frame(self, payload: dict[str, object]) -> None:
        """Deliver a frame synchronously without yielding to the reader."""
        self._dispatch(self.connection, payload)

    async def send_frame(self, connection: Connection, message: dict[str, object]) -> None:
        """Attempt a write on a previously captured connection."""
        await self._send(connection, message)


class DeviceTestCase(unittest.IsolatedAsyncioTestCase):
    """Provide a shared session and loopback device helpers."""

    async def asyncSetUp(self) -> None:
        """Create a caller-owned session and register its cleanup."""
        self.session = ClientSession()
        self.addAsyncCleanup(self.session.close)

    async def start_device(
        self,
        stream: Callable[[web.WebSocketResponse], Awaitable[None]],
        *,
        status_timeout: float = 1,
    ) -> DeviceClient:
        """Start a fake device that sends telemetry and rejects application messages."""

        async def handler(request: web.Request) -> web.WebSocketResponse:
            websocket = web.WebSocketResponse()
            await websocket.prepare(request)
            await stream(websocket)
            async for message in websocket:
                self.fail(f"Client unexpectedly sent data: {message.type}")
            return websocket

        app = web.Application()
        app.router.add_get("/ws", handler)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        port = server.make_url("/").explicit_port
        assert port is not None
        return DeviceClient(
            "127.0.0.1", port=port, session=self.session, status_timeout=status_timeout
        )

    async def command_device(
        self,
        stream: Callable[[web.WebSocketResponse], Awaitable[None]],
        *,
        index: bytes | None = None,
        routes: tuple[web.RouteDef, ...] = (),
    ) -> DeviceClient:
        """Start a fake device that can exchange commands and serve a shot index."""

        async def handler(request: web.Request) -> web.WebSocketResponse:
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            await stream(ws)
            return ws

        async def history(_: web.Request) -> web.Response:
            return web.Response(body=index, status=200 if index is not None else 404)

        app = web.Application()
        app.router.add_get("/ws", handler)
        app.router.add_get("/api/history/index.bin", history)
        app.add_routes(routes)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        port = server.make_url("/").explicit_port
        assert port is not None
        return DeviceClient("127.0.0.1", port=port, session=self.session)
