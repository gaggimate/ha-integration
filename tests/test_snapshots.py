"""Exercise the merged device snapshot stream."""

import asyncio
from contextlib import aclosing

from aiohttp import web

from gaggimate_client import (
    MachineStatus,
)
from tests._device import DeviceTestCase


class SnapshotTests(DeviceTestCase):
    """Exercise the merged device snapshot stream."""

    async def test_snapshots_include_status_only_and_firmware_transitions(self) -> None:
        """Publish controller state, pending brew confirmation and firmware progress."""
        advance = asyncio.Event()
        finish = asyncio.Event()

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "m": 1, "sys": {"s": "waiting"}})
            await ws.send_json(
                {"tp": "evt:brew:confirm", "warn": [{"k": "water_tank_low", "l": 2}]}
            )
            await advance.wait()
            await ws.send_json({"tp": "evt:status", "ct": 93, "process": {"a": 1}})
            await ws.send_json({"tp": "evt:ota-progress", "phase": 2, "progress": 120})
            await finish.wait()

        client = await self.command_device(stream)
        try:
            async with client, aclosing(client.snapshots()) as snapshots:
                event = await asyncio.wait_for(client.next_event(), 2)
                event.payload.clear()
                first = await asyncio.wait_for(anext(snapshots), 2)
                self.assertEqual(first.measurements, MachineStatus())
                self.assertEqual(first.brew_confirmation, ({"k": "water_tank_low", "l": 2},))
                first.fields.clear()
                advance.set()
                await asyncio.wait_for(client.next_event(), 2)
                updated = await asyncio.wait_for(anext(snapshots), 2)
                self.assertEqual(updated.fields["m"], 1)
                self.assertIsNone(updated.brew_confirmation)
                self.assertEqual(updated.measurements.temperature_c, 93)
                self.assertTrue(updated.firmware.updating)
                self.assertEqual(updated.firmware.progress, 100)
                finish.set()
        finally:
            advance.set()
            finish.set()
