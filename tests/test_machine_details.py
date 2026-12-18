"""Verify normalized operating state and capability-gated measurements."""

import unittest

from gaggimate_client import DeviceSnapshot, FirmwareStatus, MachineStatus, MachineWarning


class MachineDetailsTests(unittest.TestCase):
    """Exercise the typed public snapshot surface consumed by Home Assistant."""

    def test_normalizes_machine_details(self) -> None:
        """Decode measurements, a running process and connected peripherals."""
        snapshot = DeviceSnapshot(
            MachineStatus(93, 0),
            {
                "m": 1,
                "cp": True,
                "cd": True,
                "db": True,
                "gtd": 27000,
                "gt": 1,
                "sys": {"s": "ready", "c": 0},
                "process": {"a": 1, "s": "brew", "tt": "volumetric", "e": 1250, "pp": 3},
                "bc": True,
                "scaleSource": "bluetooth",
                "cw": 0,
                "warn": [{"k": "backflush", "a": False, "l": 1}, "invalid"],
            },
            {},
            ({"k": "water", "l": 2},),
            FirmwareStatus(
                {"channel": "nightly", "displayUpdateAvailable": True}, None, None, False
            ),
        )
        details = snapshot.details
        self.assertEqual(details.grind_duration_s, 27)
        self.assertTrue(details.grind_by_weight)
        self.assertTrue(details.ready)
        self.assertEqual(details.activity, "brewing")
        self.assertEqual(details.elapsed_seconds, 1.25)
        self.assertEqual(details.shot_progress_g, 3)
        self.assertEqual(details.weight_g, 0)
        self.assertEqual(details.warnings, (MachineWarning("backflush", False, 1),))
        self.assertEqual(snapshot.pending_brew_warnings, (MachineWarning("water", None, 2),))
        self.assertEqual(snapshot.firmware.update_channel, "nightly")
        self.assertTrue(snapshot.firmware.display_update_available)

    def test_legacy_weight_and_explicit_inactive_source(self) -> None:
        """Only fall back to Bluetooth weight when no source was reported."""
        fields: dict[str, object] = {"bc": True, "cw": 18}
        firmware = FirmwareStatus({}, None, None, False)
        legacy = DeviceSnapshot(MachineStatus(), fields, {}, None, firmware)
        self.assertEqual(legacy.details.weight_g, 18)
        inactive = DeviceSnapshot(
            MachineStatus(), {**fields, "scaleSource": "inactive"}, {}, None, firmware
        )
        self.assertEqual(inactive.details.scale_source, "inactive")
        self.assertIsNone(inactive.details.weight_g)

    def test_invalid_and_unsupported_measurements(self) -> None:
        """Do not surface sentinels, disconnected scales or unsupported readings."""
        snapshot = DeviceSnapshot(
            MachineStatus(),
            {
                "m": 9,
                "db": False,
                "cst": 80,
                "pkr": 15,
                "cw": 100,
                "bc": False,
                "sbat": 255,
                "lat": -1,
                "tt": float("inf"),
                "rssi": -50,
                "lnk": "uart",
            },
            {},
            None,
            FirmwareStatus({}, None, None, False),
        )
        details = snapshot.details
        self.assertIsNone(details.mode)
        self.assertIsNone(details.steam_temperature_c)
        self.assertIsNone(details.puck_resistance)
        self.assertIsNone(details.weight_g)
        self.assertIsNone(details.scale_battery)
        self.assertIsNone(details.link_latency_ms)
        self.assertIsNone(details.link_rssi)
        self.assertIsNone(details.target_temperature_c)
