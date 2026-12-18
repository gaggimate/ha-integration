"""WebSocket lifecycle, event streams and request correlation."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from copy import deepcopy
from math import isfinite
from types import TracebackType
from typing import Self
from uuid import uuid4

from aiohttp import (
    ClientConnectorDNSError,
    ClientConnectorError,
    ClientError,
    ClientSession,
    WSMsgType,
    WSServerHandshakeError,
)
from yarl import URL

from ._protocol import (
    decode_hardware_scale,
    decode_message,
    merge_measurements,
    parse_profiles,
    parse_warnings,
)
from ._state import Connection, is_active_process, snapshot
from ._update_state import apply_update_progress, apply_update_settings, reset_finished_update
from .exceptions import GaggiMateConnectionError, GaggiMateDeviceError, GaggiMateTimeoutError
from .models import DeviceSnapshot, MachineEvent, MachineStatus

_LOGGER = logging.getLogger(__name__)
_MAX_MESSAGE_BYTES = 4 * 1024 * 1024
_OTA_REFRESH_DELAY = 2.0
_REQUEST_TIMEOUT = 30.0
_SEND_TIMEOUT = 5.0


class Transport:
    def __init__(
        self,
        host: str,
        *,
        port: int = 80,
        session: ClientSession,
        connect_timeout: float = 10,
        status_timeout: float = 15,
        use_ssl: bool = False,
    ) -> None:
        """Configure the endpoint without opening a connection.

        Timeouts are in seconds. The caller retains ownership of the session.
        """
        host = host.strip()
        if not host or any(char.isspace() or char in "/?#@[]\\%" for char in host):
            raise ValueError("Host must be a hostname or unbracketed IP address")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Port must be an integer between 1 and 65535")
        if not all(isfinite(value) and value > 0 for value in (connect_timeout, status_timeout)):
            raise ValueError("Timeouts must be finite and positive")
        self._url = URL.build(scheme="wss" if use_ssl else "ws", host=host, port=port, path="/ws")
        self._session = session
        self._connect_timeout = connect_timeout
        self._status_timeout = status_timeout
        self._connection: Connection | None = None
        self._opening = False
        self._connection_generation = 0

    @property
    def connection_generation(self) -> int:
        """Count successful WebSocket opens on this client, starting at zero."""
        return self._connection_generation

    @property
    def connected(self) -> bool:
        """Return whether the current WebSocket is open and has not failed."""
        connection = self._connection
        return (
            connection is not None
            and connection.failure is None
            and not connection.websocket.closed
        )

    async def __aenter__(self) -> Self:
        """Open the WebSocket; the first numeric reading confirms a usable stream."""
        if self._connection is not None or self._opening:
            raise RuntimeError("The GaggiMate client already has an active connection")
        self._opening = True
        try:
            async with asyncio.timeout(self._connect_timeout):
                ws = await self._session.ws_connect(
                    self._url,
                    max_msg_size=_MAX_MESSAGE_BYTES,
                )
        except TimeoutError as err:
            raise GaggiMateTimeoutError("Timed out connecting to GaggiMate") from err
        except WSServerHandshakeError as err:
            raise GaggiMateConnectionError(
                f"GaggiMate WebSocket handshake failed (HTTP {err.status})"
            ) from err
        except ClientConnectorDNSError as err:
            raise GaggiMateConnectionError("Could not resolve GaggiMate hostname") from err
        except ClientConnectorError as err:
            raise GaggiMateConnectionError("Could not establish GaggiMate connection") from err
        except (ClientError, OSError) as err:
            raise GaggiMateConnectionError("Could not connect to GaggiMate") from err
        finally:
            self._opening = False
        connection = self._connection = Connection(ws)
        self._connection_generation += 1
        connection.reader = asyncio.create_task(self._read_messages(connection))
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close this WebSocket without closing the shared session."""
        connection = self._connection
        if connection is not None:
            self._connection = None
            try:
                if connection.reader is not None:
                    connection.reader.cancel()
                    await asyncio.gather(connection.reader, return_exceptions=True)
            finally:
                self._mark_closed(connection)
                try:
                    async with asyncio.timeout(self._connect_timeout):
                        await connection.websocket.close()
                except TimeoutError:
                    _LOGGER.debug("Timed out closing GaggiMate WebSocket")

    async def status_updates(self) -> AsyncGenerator[MachineStatus]:
        """Yield fresh snapshots while the client is open; use one iterator at a time."""
        connection = self._connection
        if connection is None or connection.reading:
            raise RuntimeError("Status updates require an open client and a single reader")
        connection.reading = True
        try:
            while True:
                async with asyncio.timeout(self._status_timeout):
                    while not connection.updates:
                        if connection.failure is not None:
                            raise connection.failure
                        change = connection.change
                        await change.wait()
                yield connection.updates.popleft()
        except TimeoutError as err:
            raise GaggiMateTimeoutError("Timed out waiting for GaggiMate telemetry") from err
        finally:
            connection.reading = False

    @property
    def status_fields(self) -> dict[str, object]:
        """Return a detached snapshot of all reported firmware status fields."""
        return deepcopy(self._connection.fields) if self._connection else {}

    async def snapshots(self) -> AsyncGenerator[DeviceSnapshot]:
        """Yield the latest device state, including updates without numeric telemetry.

        Slow consumers may skip intermediate snapshots. Use next_event for discrete events.
        A stale status stream raises even when unrelated messages still arrive.
        """
        connection = self._require_connection()
        seen = 0
        clock = asyncio.get_running_loop().time
        opened_at = clock()
        while True:
            if connection.failure is not None:
                raise connection.failure
            deadline = max(
                max(connection.last_status_at or opened_at, connection.update_status_baseline)
                + self._status_timeout,
                connection.update_grace_until,
            )
            if clock() >= deadline:
                raise GaggiMateTimeoutError("Timed out waiting for GaggiMate status")
            if connection.last_status_at is not None and seen != connection.revision:
                seen = connection.revision
                yield snapshot(connection)
                continue
            try:
                async with asyncio.timeout_at(deadline):
                    await connection.change.wait()
            except TimeoutError as err:
                raise GaggiMateTimeoutError("Timed out waiting for GaggiMate status") from err

    def _schedule_update_refresh(self, connection: Connection) -> None:
        refresh = connection.update_refresh
        if refresh is None or refresh.done():
            connection.update_refresh = asyncio.create_task(self._refresh_updates(connection))

    async def _refresh_updates(self, connection: Connection) -> None:
        await asyncio.sleep(_OTA_REFRESH_DELAY)
        if connection.failure is None:
            try:
                await self._send(connection, {"tp": "req:ota-settings"})
            except GaggiMateConnectionError:
                _LOGGER.debug("Could not refresh firmware settings", exc_info=True)

    async def next_event(self) -> MachineEvent:
        """Read the next event or unsolicited response; the oldest is dropped on overflow."""
        connection = self._connection
        if connection is None:
            raise GaggiMateConnectionError("GaggiMate is not connected")
        while connection.events.empty():
            if connection.failure is not None:
                raise connection.failure
            await connection.change.wait()
        event = connection.events.get_nowait()
        connection.events.task_done()
        return event

    async def _read_messages(self, connection: Connection) -> None:
        """Dispatch messages from the only reader on this connection."""
        try:
            async for message in connection.websocket:
                if message.type == WSMsgType.ERROR:
                    raise GaggiMateConnectionError("GaggiMate WebSocket receive failed") from (
                        connection.websocket.exception()
                    )
                if message.type == WSMsgType.TEXT and (payload := decode_message(message.data)):
                    self._dispatch(connection, payload)
        except GaggiMateConnectionError as err:
            connection.failure = err
        except (ClientError, OSError) as err:
            connection.failure = GaggiMateConnectionError("Could not receive GaggiMate data")
            connection.failure.__cause__ = err
        finally:
            self._mark_closed(connection)
            if connection.update_refresh is not None:
                connection.update_refresh.cancel()
                await asyncio.gather(connection.update_refresh, return_exceptions=True)

    @staticmethod
    def _mark_closed(connection: Connection) -> None:
        connection.failure = connection.failure or GaggiMateConnectionError(
            "GaggiMate WebSocket closed"
        )
        connection.change.set()
        for _, waiter in connection.pending.values():
            if not waiter.done():
                waiter.set_exception(connection.failure)

    def _dispatch(self, connection: Connection, payload: dict[str, object]) -> None:
        kind = payload.get("tp")
        if kind == "evt:hardware-scale":
            connection.hardware_scale = decode_hardware_scale(payload)
            return
        if kind == "evt:status":
            self._apply_status(connection, payload)
        elif isinstance(kind, str):
            self._apply_event(connection, kind, payload)
            self._route_message(connection, kind, payload)
        connection.notify_change()

    def _apply_status(self, connection: Connection, payload: dict[str, object]) -> None:
        previous_update = connection.fields.get("up")
        if "up" in connection.fields and "up" in payload and previous_update != payload["up"]:
            self._schedule_update_refresh(connection)
        connection.fields.update(payload)
        process = connection.fields.get("process")
        if connection.fields.get("m") not in (None, 1) or is_active_process(process):
            connection.brew_confirmation = None
        if connection.update_phase == 4:
            reset_finished_update(connection)
        connection.last_status_at = asyncio.get_running_loop().time()
        status = merge_measurements(payload, connection.status)
        if status is not None:
            connection.status = status
            if (
                connection.ready
                or status.temperature_c is not None
                or status.pressure_bar is not None
            ):
                connection.ready = True
                connection.updates.append(status)

    def _apply_event(self, connection: Connection, kind: str, payload: dict[str, object]) -> None:
        accepted = not payload.get("error") and payload.get("success") is not False
        if kind == "res:ota-settings" and accepted:
            apply_update_settings(connection, payload)
        elif kind == "evt:ota-progress":
            if apply_update_progress(connection, payload):
                self._schedule_update_refresh(connection)
        elif kind == "evt:brew:confirm":
            connection.brew_confirmation = parse_warnings(payload.get("warn"))
        elif kind == "evt:brew:confirm:cancel":
            connection.brew_confirmation = None
        elif kind == "res:profiles:list" and isinstance(payload.get("profiles"), list) and accepted:
            connection.profiles = parse_profiles(payload["profiles"])

    @staticmethod
    def _route_message(connection: Connection, kind: str, payload: dict[str, object]) -> None:
        rid = payload.get("rid")
        pending = connection.pending.get(rid) if isinstance(rid, str) else None
        if pending is not None and kind == pending[0] and not pending[1].cancelled():
            waiter = pending[1]
            if not waiter.done():
                waiter.set_result(payload)
        elif kind.startswith(("evt:", "res:")):
            if connection.events.full():
                connection.events.get_nowait()
                connection.events.task_done()
            connection.events.put_nowait(MachineEvent(kind, deepcopy(payload)))

    def _require_connection(self) -> Connection:
        connection = self._connection
        if connection is None or not self.connected:
            raise GaggiMateConnectionError("GaggiMate is not connected")
        return connection

    def _require_fresh_status(self, connection: Connection) -> None:
        # A control may have waited for the lock across a disconnect or reconnect.
        if connection is not self._require_connection():
            raise GaggiMateConnectionError("GaggiMate connection is no longer active")
        last_status = connection.last_status_at
        if (
            last_status is None
            or asyncio.get_running_loop().time() - last_status > self._status_timeout
        ):
            raise GaggiMateDeviceError("GaggiMate status is missing or stale")

    def _fail_write(self, connection: Connection, failure: GaggiMateConnectionError) -> None:
        # Unlike a peer close, uncertain delivery invalidates even buffered readings.
        if connection.failure is not None:
            return
        connection.failure = failure
        connection.updates.clear()
        while not connection.events.empty():
            connection.events.get_nowait()
            connection.events.task_done()
        self._mark_closed(connection)
        if connection.reader is not None:
            connection.reader.cancel()

    async def _send(self, connection: Connection, message: dict[str, object]) -> None:
        if connection is not self._connection or connection.failure is not None:
            raise GaggiMateConnectionError("GaggiMate connection is no longer active")
        try:
            async with asyncio.timeout(_SEND_TIMEOUT):
                await connection.websocket.send_json(message)
        except TimeoutError as err:
            # The frame may already be on the wire. Fail the stream, never replay commands.
            failure = GaggiMateTimeoutError("Timed out sending GaggiMate message; delivery unknown")
            self._fail_write(connection, failure)
            raise failure from err
        except asyncio.CancelledError:
            # aiohttp can suspend in drain after writing the frame. Only task
            # cancellation interrupts the write from outside the send coroutine.
            task = asyncio.current_task()
            if task is not None and task.cancelling():
                self._fail_write(
                    connection,
                    GaggiMateConnectionError("GaggiMate send cancelled; delivery unknown"),
                )
            raise
        except (ClientError, OSError) as err:
            raise GaggiMateConnectionError("Could not send GaggiMate message") from err

    async def _request(self, kind: str, **fields: object) -> dict[str, object]:
        connection = self._require_connection()
        rid = str(uuid4())
        waiter: asyncio.Future[dict[str, object]] = asyncio.get_running_loop().create_future()
        connection.pending[rid] = ("res:" + kind.removeprefix("req:"), waiter)
        try:
            async with asyncio.timeout(_REQUEST_TIMEOUT):
                await self._send(connection, {**fields, "tp": kind, "rid": rid})
                result = await waiter
        except TimeoutError as err:
            raise GaggiMateTimeoutError("Timed out waiting for GaggiMate response") from err
        finally:
            connection.pending.pop(rid)
            if not waiter.done():
                waiter.cancel()
            elif not waiter.cancelled():
                waiter.exception()
        if result.get("error") or result.get("success") is False:
            raise GaggiMateDeviceError(str(result.get("error") or "Request rejected by GaggiMate"))
        return result

    async def _command(self, kind: str, **fields: object) -> None:
        await self._send(self._require_connection(), {**fields, "tp": kind})
