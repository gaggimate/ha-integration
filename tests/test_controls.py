"""Exercise machine commands and safeguards."""

import asyncio
from contextlib import aclosing

from aiohttp import web

from gaggimate_client import (
    GaggiMateDeviceError,
    ProfileSummary,
)
from tests._device import DeviceTestCase


class ControlTests(DeviceTestCase):
    """Exercise machine commands and safeguards."""

    async def test_busy_machine_refuses_update_and_grind(self) -> None:
        """Do not send mutating commands when another machine process is active."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json(
                {"tp": "evt:status", "ct": 91, "gact": 0, "process": {"a": 1, "s": "brew"}}
            )
            async for message in ws:
                self.fail(f"Unexpected command: {message.type}")

        client = await self.command_device(stream)
        async with client, aclosing(client.status_updates()) as updates:
            await anext(updates)
            with self.assertRaises(GaggiMateDeviceError):
                await client.set_grinding(True)
            with self.assertRaises(GaggiMateDeviceError):
                await client.start_firmware_update("display")

    async def test_repeated_steam_request_sends_one_toggle(self) -> None:
        """Suppress a duplicate toggle until the reported heater state catches up."""
        commands: list[object] = []

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "ct": 91, "m": 1, "sa": False})
            async for message in ws:
                commands.append(message.json())
                await ws.send_json({"tp": "evt:test:received"})

        client = await self.command_device(stream)
        async with client, aclosing(client.snapshots()) as snapshots:
            await asyncio.wait_for(anext(snapshots), 2)
            await asyncio.gather(client.set_steam_heater(True), client.set_steam_heater(True))
            await asyncio.wait_for(client.next_event(), 2)
        self.assertEqual(commands, [{"tp": "req:steam:toggle"}])

    async def test_control_requests_match_firmware_protocol(self) -> None:
        """Verify wire messages for controls that the HA adapter will call."""
        commands: list[dict[str, object]] = []

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "ct": 91, "tt": 92, "m": 1})
            async for message in ws:
                request: dict[str, object] = message.json()
                commands.append({key: value for key, value in request.items() if key != "rid"})
                kind = str(request["tp"])
                if "rid" in request:
                    response = {"tp": "res:" + kind[4:], "rid": request["rid"]}
                    if kind.startswith(("req:flush:", "req:cleaning:")):
                        response["success"] = True
                    await ws.send_json(response)

        client = await self.command_device(stream)
        async with asyncio.timeout(3), client, aclosing(client.snapshots()) as updates:
            await anext(updates)
            await client.set_mode(1)
            await client.set_temperature(93)
            await client.start_brew()
            await client.start_brew(ignore_warnings=True)
            await client.cancel_brew_confirmation()
            await client.stop_brew()
            await client.clear_process()
            await client.tare_scale()
            await client.start_flush()
            await client.stop_flush()
            await client.start_cleaning("backflush")
            await client.complete_cleaning("descaling")
            await client.select_profile("default")
        self.assertEqual(
            commands,
            [
                {"tp": "req:change-mode", "mode": 1},
                {"tp": "req:raise-temp"},
                {"tp": "req:process:activate"},
                {"tp": "req:process:activate", "ignoreWarnings": True},
                {"tp": "req:brew:confirm:cancel"},
                {"tp": "req:process:deactivate"},
                {"tp": "req:process:clear"},
                {"tp": "req:scale:tare"},
                {"tp": "req:flush:start"},
                {"tp": "req:flush:stop"},
                {"tp": "req:cleaning:backflush:start"},
                {"tp": "req:cleaning:descaling:complete"},
                {"tp": "req:profiles:select", "id": "default"},
            ],
        )

    async def test_malformed_flush_and_cleaning_acknowledgements(self) -> None:
        """Do not accept a missing or non-boolean success flag as an acknowledgement."""

        async def stream(ws: web.WebSocketResponse) -> None:
            flush = await ws.receive_json()
            await ws.send_json({"tp": "res:flush:start", "rid": flush["rid"]})
            cleaning = await ws.receive_json()
            await ws.send_json(
                {"tp": "res:cleaning:backflush:complete", "rid": cleaning["rid"], "success": 1}
            )

        client = await self.command_device(stream)
        async with asyncio.timeout(3), client:
            with self.assertRaisesRegex(GaggiMateDeviceError, "Invalid acknowledgement"):
                await client.start_flush()
            with self.assertRaisesRegex(GaggiMateDeviceError, "Invalid acknowledgement"):
                await client.complete_cleaning("backflush")

    async def test_profile_summaries_preserve_labels_and_utility(self) -> None:
        """Retain distinct same-label profiles without breaking the existing mapping."""

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "ct": 91})
            for _ in range(2):
                request = await ws.receive_json()
                self.assertEqual(request["tp"], "req:profiles:list")
                self.assertIs(request["minimal"], True)
                await ws.send_json(
                    {
                        "tp": "res:profiles:list",
                        "rid": request["rid"],
                        "profiles": [
                            {"id": "brew", "label": "Espresso", "utility": False},
                            {"id": "utility", "label": "Espresso", "utility": True},
                            {"id": "old", "label": "Espresso (brew)"},
                        ],
                    }
                )

        client = await self.command_device(stream)
        async with asyncio.timeout(3), client:
            self.assertEqual(
                await client.list_profile_summaries(),
                [
                    ProfileSummary("brew", "Espresso", False),
                    ProfileSummary("utility", "Espresso", True),
                    ProfileSummary("old", "Espresso (brew)"),
                ],
            )
            self.assertEqual(
                (await anext(client.snapshots())).profiles,
                {
                    "Espresso (brew)*": "brew",
                    "Espresso (utility)": "utility",
                    "Espresso (brew)": "old",
                },
            )
            self.assertEqual(
                await client.list_profiles(), {"Espresso": "utility", "Espresso (brew)": "old"}
            )

    async def test_grind_target_uses_firmware_units_and_waits_for_status(self) -> None:
        """Use relative one-second steps against the reported millisecond target."""
        commands: list[object] = []

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "ct": 91, "gt": 0, "gtd": 20000})
            async for message in ws:
                commands.append(message.json())
                await ws.send_json({"tp": "evt:status", "gtd": 20000 + 1000 * len(commands)})

        client = await self.command_device(stream)
        async with asyncio.timeout(3), client, aclosing(client.snapshots()) as updates:
            await anext(updates)
            await client.set_grind_target("duration", 22)
            self.assertEqual(client.status_fields["gtd"], 22000)
        self.assertEqual(commands, [{"tp": "req:raise-grind-target"}] * 2)

    async def test_pressure_sensor_does_not_block_control_commands(self) -> None:
        """Allow grinding and updates on an idle pressure-capable machine."""
        commands: list[object] = []

        async def stream(ws: web.WebSocketResponse) -> None:
            await ws.send_json({"tp": "evt:status", "cp": True, "gact": 0, "process": None})
            async for message in ws:
                request = message.json()
                kind = request["tp"]
                commands.append(kind)
                if kind in ("req:grind:activate", "req:grind:deactivate"):
                    active = kind == "req:grind:activate"
                    await ws.send_json(
                        {
                            "tp": "evt:status",
                            "gact": int(active),
                            "process": ({"a": 1, "s": "grind"} if active else None),
                        }
                    )
                elif kind == "req:ota-settings":
                    await ws.send_json({"tp": "res:ota-settings"})

        client = await self.command_device(stream)
        async with asyncio.timeout(3), client, aclosing(client.snapshots()) as updates:
            await anext(updates)
            await client.set_grinding(True)
            self.assertEqual((await anext(updates)).fields["gact"], 1)
            await client.set_grinding(False)
            self.assertEqual((await anext(updates)).fields["gact"], 0)
            await client.start_firmware_update("display")
            await client.next_event()
        self.assertEqual(
            commands,
            ["req:grind:activate", "req:grind:deactivate", "req:ota-start", "req:ota-settings"],
        )

    async def test_profile_list_requests_minimal_data_and_details_on_demand(self) -> None:
        """Keep the normal list small while allowing a full profile to be fetched by ID."""

        async def stream(ws: web.WebSocketResponse) -> None:
            listing = await ws.receive_json()
            self.assertIs(listing["minimal"], True)
            await ws.send_json(
                {
                    "tp": "res:profiles:list",
                    "rid": listing["rid"],
                    "profiles": [{"id": "p1", "label": "Default"}],
                }
            )
            request = await ws.receive_json()
            self.assertEqual(request["tp"], "req:profiles:load")
            self.assertEqual(request["id"], "p1")
            await ws.send_json(
                {
                    "tp": "res:profiles:load",
                    "rid": request["rid"],
                    "profile": {"id": "p1", "label": "Default", "phases": []},
                }
            )

        client = await self.command_device(stream)
        async with asyncio.timeout(3), client:
            self.assertEqual(await client.list_profiles(), {"Default": "p1"})
            self.assertEqual((await client.get_profile("p1"))["phases"], [])
