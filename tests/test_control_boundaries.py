"""Boundary conditions for relative commands, interlocks and OTA starts."""

import asyncio
import json
from functools import partial
from unittest.mock import patch

from aiohttp import web

from gaggimate_client import (
    GaggiMateConnectionError,
    GaggiMateDeviceError,
    GaggiMateTimeoutError,
)
from tests._device import DeviceClient, DeviceTestCase


class ControlBoundaryTests(DeviceTestCase):
    """Use a loopback device with an explicit barrier for partial status frames."""

    ws: web.WebSocketResponse

    async def open_machine(self, **fields: object) -> DeviceClient:
        """Capture actual wire commands and allow the device to change state."""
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

    async def test_invalid_commands_never_reach_device(self) -> None:
        """Reject unknown command variants before they reach the wire."""
        client = await self.open_machine(sys="waiting", gact=0)
        with self.assertRaisesRegex(GaggiMateDeviceError, "Controller state"):
            await client.start_brew()
        for mode in (-1, 5, True):
            with self.assertRaises(ValueError):
                await client.set_mode(mode)
        options = json.loads('{"cleaning": "rinse", "component": "all"}')
        with self.assertRaises(ValueError):
            await client.start_cleaning(options["cleaning"])
        with self.assertRaises(ValueError):
            await client.complete_cleaning(options["cleaning"])
        with self.assertRaises(ValueError):
            await client.start_firmware_update(options["component"])
        with self.assertRaisesRegex(GaggiMateDeviceError, "channel"):
            await client.check_for_updates()
        await self.ws.send_json({"tp": "evt:status", "sys": {"s": "ready"}})
        await self.ws.send_json({"tp": "res:ota-settings", "channel": "latest"})
        await asyncio.wait_for(client.next_event(), 2)
        await client.set_mode(4)
        await client.check_for_updates()
        for _ in range(2):
            await asyncio.wait_for(client.next_event(), 2)
        self.assertEqual(
            self.commands,
            [
                {"tp": "req:change-mode", "mode": 4},
                {"tp": "req:ota-settings", "update": True, "channel": "latest"},
            ],
        )

    async def test_switches_require_booleans(self) -> None:
        """Reject non-boolean inputs before issuing any switch commands."""
        client = await self.open_machine(m=1, sa=False, gact=0, gt=0)
        for setter in (client.set_grinding, client.set_grind_by_weight, client.set_steam_heater):
            for invalid in json.loads('["false", null, 2, 0, 1]'):
                with (
                    self.subTest(setter=setter.__name__, value=invalid),
                    self.assertRaises(ValueError),
                ):
                    await setter(invalid)
        await client.set_mode(1)
        await asyncio.wait_for(client.next_event(), 2)
        self.assertEqual(self.commands, [{"tp": "req:change-mode", "mode": 1}])

    async def test_temperature_waits_for_reported_target(self) -> None:
        """Guard duplicate and conflicting requests until the actual target arrives."""
        client = await self.open_machine(tt=90)
        async with asyncio.timeout(2):
            await client.set_temperature(92)
            await client.next_event()
            await client.next_event()
            await client.set_temperature(92)
            self.assertEqual((await anext(client.snapshots())).details.target_temperature_c, 90)
            for reading in (91, 92):
                await self.ws.send_json({"tp": "evt:status", "tt": reading})
                await self.ws.send_json({"tp": "evt:sync"})
                await client.next_event()
                if reading == 91:
                    await client.set_temperature(92)
                    with self.assertRaisesRegex(GaggiMateDeviceError, "pending"):
                        await client.set_temperature(89)
            await client.set_temperature(91)
            await client.next_event()
        self.assertEqual(self.commands, [{"tp": "req:raise-temp"}] * 2 + [{"tp": "req:lower-temp"}])

    async def test_temperature_pending_expires_without_confirmation(self) -> None:
        """Allow a retry from reported telemetry after the guard expires."""
        client = await self.open_machine(tt=90)
        with patch("gaggimate_client._controls._TEMPERATURE_SETTLE", 0):
            await client.set_temperature(91)
        await client.set_temperature(91)
        for _ in range(2):
            await asyncio.wait_for(client.next_event(), 2)
        self.assertEqual(self.commands, [{"tp": "req:raise-temp"}] * 2)

    async def test_temperature_and_grind_numeric_limits(self) -> None:
        """Reject nonfinite targets, oversized jumps and invalid telemetry."""
        client = await self.open_machine(tt=90, gt=1, gtv=True)
        for bad in (float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                await client.set_temperature(bad)
            with self.assertRaises(ValueError):
                await client.set_grind_target("weight", bad)
        with self.assertRaisesRegex(ValueError, "too large"):
            await client.set_temperature(241)
        with self.assertRaisesRegex(GaggiMateDeviceError, "target is unknown"):
            await client.set_grind_target("weight", 10)
        await client.set_temperature(90.2)
        await client.set_temperature(89)
        await asyncio.wait_for(client.next_event(), 2)
        self.assertEqual(self.commands, [{"tp": "req:lower-temp"}])
        async with asyncio.timeout(2):
            for value in (None, True, 10**400):
                await self.ws.send_json({"tp": "evt:status", "tt": value})
                await self.ws.send_json({"tp": "evt:sync"})
                await client.next_event()
                with self.assertRaisesRegex(GaggiMateDeviceError, "temperature is unknown"):
                    await client.set_temperature(91)

    async def test_steam_standby_and_pending_expiry(self) -> None:
        """Standby prevents toggles; stale unconfirmed requests can be retried."""
        client = await self.open_machine(m=0, sa=0)
        with self.assertRaisesRegex(GaggiMateDeviceError, "unknown"):
            await client.set_steam_heater(True)
        async with asyncio.timeout(2):
            await self.ws.send_json({"tp": "evt:status", "sa": False})
            await self.ws.send_json({"tp": "evt:sync"})
            await client.next_event()
            await client.set_steam_heater(False)
            with self.assertRaisesRegex(GaggiMateDeviceError, "standby"):
                await client.set_steam_heater(True)
            await self.ws.send_json({"tp": "evt:status", "m": 1})
            await self.ws.send_json({"tp": "evt:sync"})
            await client.next_event()
            with patch("gaggimate_client._controls._STEAM_TOGGLE_SETTLE", 0):
                await client.set_steam_heater(True)
            await client.set_steam_heater(True)
            for _ in range(2):
                await client.next_event()
        self.assertEqual(self.commands, [{"tp": "req:steam:toggle"}] * 2)

    async def test_grinder_flags_and_integer_target(self) -> None:
        """Unknown flags block changes; equal flags do not send duplicate commands."""
        client = await self.open_machine(gact=2, gt=False)
        with self.assertRaisesRegex(GaggiMateDeviceError, "Grinder state"):
            await client.set_grinding(False)
        with self.assertRaisesRegex(GaggiMateDeviceError, "target type"):
            await client.set_grind_by_weight(True)
        await self.ws.send_json({"tp": "evt:status", "gact": 0, "gt": 0})
        await self.ws.send_json({"tp": "evt:sync"})
        await asyncio.wait_for(client.next_event(), 2)
        await client.set_grinding(False)
        await client.set_grind_by_weight(False)
        await client.set_grind_by_weight(True)
        await asyncio.wait_for(client.next_event(), 2)
        self.assertEqual(self.commands, [{"tp": "req:change-grind-target", "target": 1}])
        self.assertIs(type(self.commands[0]["target"]), int)

    async def test_weight_clamp_and_early_stop(self) -> None:
        """A concurrent adjustment reaching the clamped target ends stepping early."""
        commands: list[object] = []

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "gt": 1, "gtv": 7})
            async for message in ws:
                commands.append(message.json())
                await ws.send_json({"tp": "evt:status", "gtv": 5})

        client = await self.command_device(stream)
        async with asyncio.timeout(2), client:
            await anext(client.snapshots())
            await client.set_grind_target("weight", 0)
            await client.set_grind_target("weight", 4)
        self.assertEqual(commands, [{"tp": "req:lower-grind-target"}])

    async def test_stall_timeout_and_settle_are_distinct(self) -> None:
        """An unconfirmed final step is tolerated, unlike a stall or total timeout."""
        client = await self.open_machine(gt=1, gtv=249.5)
        async with asyncio.timeout(2):
            with patch("gaggimate_client._controls._GRIND_TARGET_SETTLE", 0.01):
                await client.set_grind_target("weight", 999)
            await client.next_event()
            self.assertEqual(self.commands, [{"tp": "req:raise-grind-target"}])
            with (
                patch("gaggimate_client._controls._GRIND_TARGET_STALL", 0.02),
                self.assertRaisesRegex(GaggiMateDeviceError, "stopped moving"),
            ):
                await client.set_grind_target("weight", 245)
            await client.next_event()
            with (
                patch("gaggimate_client._controls._GRIND_TARGET_TIMEOUT", 0.01),
                self.assertRaisesRegex(GaggiMateTimeoutError, "adjusting grind"),
            ):
                await client.set_grind_target("weight", 248)
            await client.next_event()
            self.assertEqual(self.commands[1:], [{"tp": "req:lower-grind-target"}] * 2)
            await client.set_grind_target("weight", 249.5)

    async def test_disconnect_during_final_step(self) -> None:
        """A closed socket must not be mistaken for an ordinary settle timeout."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "gt": 0, "gtd": 10000})
            await ws.receive_json()
            await ws.close()

        client = await self.command_device(stream)
        async with asyncio.timeout(2), client:
            await anext(client.snapshots())
            with self.assertRaises(GaggiMateConnectionError):
                await client.set_grind_target("duration", 11)

    async def test_ota_progress_wins_over_send_error(self) -> None:
        """Firmware activity received while sending survives a late socket error."""
        client = await self.open_machine(gact=0)
        connection = client.connection

        async def interrupted(frame: dict[str, object], _: object) -> None:
            await self.ws.send_json(frame)
            await client.next_event()
            raise OSError("send interrupted")

        frames: tuple[dict[str, object], ...] = (
            {"tp": "res:ota-settings", "updating": True},
            {"tp": "evt:ota-progress", "phase": 2, "progress": 30},
        )
        async with asyncio.timeout(2):
            for frame in frames:
                with (
                    patch.object(
                        connection.websocket, "send_json", side_effect=partial(interrupted, frame)
                    ),
                    self.assertRaises(GaggiMateConnectionError),
                ):
                    await client.start_firmware_update("display")
                self.assertTrue((await anext(client.snapshots())).firmware.updating)
                self.assertGreater(connection.update_grace_until, asyncio.get_running_loop().time())
                await self.ws.send_json({"tp": "res:ota-settings", "updating": False})
                await client.next_event()
            self.assertEqual((await anext(client.snapshots())).firmware.progress, 30)
