"""Exercise bounded buffering and resource ownership against loopback WebSockets."""

import asyncio
import gc
import weakref
from contextlib import aclosing
from unittest.mock import patch

from aiohttp import web

from gaggimate_client import GaggiMateClient, GaggiMateConnectionError, MachineStatus
from tests._device import DeviceTestCase


class EnduranceTests(DeviceTestCase):
    """Stress the real transport without hardware or process memory thresholds."""

    async def test_slow_consumer_keeps_only_latest_status_and_events(self) -> None:
        """Overrun both queues repeatedly, then drain the exact retained FIFO tails."""
        capacity = 64
        batch = 4096
        rounds = 3

        async def stream(ws: web.WebSocketResponse) -> None:
            for start in range(0, rounds * batch, batch):
                request = await ws.receive_json()
                for seq in range(start, start + batch):
                    await ws.send_json({"tp": "evt:status", "ct": seq})
                    if seq % 8 == 0:
                        await ws.send_json({"tp": "evt:sample", "seq": seq})
                    if seq % 128 == 127:
                        await asyncio.sleep(0)
                # The single reader must dispatch every preceding frame before this reply.
                await ws.send_json(
                    {"tp": "res:profiles:list", "rid": request["rid"], "profiles": []}
                )
            await ws.receive()

        client = await self.command_device(stream)
        async with (
            asyncio.timeout(60),
            client,
            aclosing(client.status_updates()) as updates,
            aclosing(client.snapshots()) as snapshots,
        ):
            connection = client._require_connection()  # pyright: ignore[reportPrivateUsage]
            self.assertEqual(connection.updates.maxlen, capacity)
            self.assertEqual(connection.events.maxsize, capacity)
            for end in range(batch, rounds * batch + 1, batch):
                self.assertEqual(await client.list_profiles(), {})
                self.assertFalse(connection.pending)
                self.assertEqual(len(connection.updates), capacity)
                self.assertEqual(connection.events.qsize(), capacity)
                self.assertEqual((await anext(snapshots)).measurements, MachineStatus(end - 1))
                for seq in range(end - capacity, end):
                    self.assertEqual(await anext(updates), MachineStatus(seq))
                for seq in range(end - 8 * capacity, end, 8):
                    event = await client.next_event()
                    self.assertEqual(event.kind, "evt:sample")
                    self.assertEqual(event.payload["seq"], seq)
                self.assertFalse(connection.updates)
                self.assertTrue(connection.events.empty())
                async with asyncio.timeout(1):
                    await connection.events.join()
        self.assertTrue(connection.websocket.closed)
        self.assertFalse(self.session.closed)

    async def test_repeated_disconnects_release_connection_resources(self) -> None:
        """Alternate local and remote closes with an outstanding request and OTA refresh."""
        cycles = 50
        opened = 0
        released: list[weakref.ReferenceType[object]] = []

        async def stream(ws: web.WebSocketResponse) -> None:
            nonlocal opened
            opened += 1
            cycle = opened
            await ws.send_json({"tp": "evt:status", "ct": cycle, "up": False})
            await ws.receive_json()
            await ws.send_json({"tp": "evt:status", "pr": 1, "up": True})
            if cycle % 2:
                await ws.close()
            else:
                await ws.receive()

        client = await self.command_device(stream)
        # Keep the refresh pending even when CI pauses between frames.
        with patch("gaggimate_client._transport._OTA_REFRESH_DELAY", 3600):
            async with asyncio.timeout(60):
                for cycle in range(1, cycles + 1):
                    await self._exercise_cycle(client, cycle, released)
                    self.assertFalse(self.session.closed)
                    self.assertEqual(client.status_fields, {})

        self.assertEqual(opened, cycles)
        # Let completion callbacks release their arguments before collecting cycles.
        await asyncio.sleep(0)
        gc.collect()
        self.assertEqual(sum(ref() is not None for ref in released), 0)
        await self.session.close()
        self.assertTrue(self.session.closed)

    async def _exercise_cycle(
        self, client: GaggiMateClient, cycle: int, released: list[weakref.ReferenceType[object]]
    ) -> None:
        async with asyncio.TaskGroup() as tasks:
            async with client, aclosing(client.status_updates()) as updates:
                connection = client._require_connection()  # pyright: ignore[reportPrivateUsage]
                self.assertEqual(await anext(updates), MachineStatus(cycle))
                request = tasks.create_task(self._expect_disconnect(client))
                self.assertEqual(await anext(updates), MachineStatus(cycle, 1))
                if cycle % 2:
                    await request
                else:
                    self.assertEqual(len(connection.pending), 1)
            await request

        reader = connection.reader
        refresh = connection.update_refresh
        assert reader is not None
        assert refresh is not None
        self.assertTrue(reader.done())
        self.assertTrue(refresh.cancelled())
        self.assertTrue(connection.websocket.closed)
        self.assertFalse(connection.pending)
        self.assertFalse(connection.reading)
        # Connection is slotted without a weakref slot; track its owned objects instead.
        released.extend(
            weakref.ref(obj) for obj in (reader, refresh, connection.events, connection.websocket)
        )

    async def _expect_disconnect(self, client: GaggiMateClient) -> None:
        with self.assertRaises(GaggiMateConnectionError):
            await client.list_profiles()
