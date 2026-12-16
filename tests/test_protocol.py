"""Tests for the private parser using synthetic protocol messages."""

import unittest
from dataclasses import FrozenInstanceError

from gaggimate_client import MachineStatus
from gaggimate_client._protocol import decode_status


class ProtocolTests(unittest.TestCase):
    """Verify the decoder with synthetic firmware frames."""

    def test_partial_frames_and_explicit_null(self) -> None:
        """Distinguish omitted fields from explicit null and numeric zero."""
        previous = MachineStatus(93.5, 8.0)
        status = decode_status('{"tp":"evt:status","pr":0}', previous)
        self.assertEqual(status, MachineStatus(93.5, 0.0))
        self.assertEqual(previous, MachineStatus(93.5, 8.0))
        self.assertEqual(
            decode_status('{"tp":"evt:status","ct":null}', previous),
            MachineStatus(None, 8.0),
        )

    def test_ignores_irrelevant_and_invalid_frames(self) -> None:
        """Ignore non-telemetry messages and malformed or unusable values."""
        for frame in (
            "{",
            "[]",
            "null",
            "true",
            '{"tp":"evt:other","ct":90}',
            '{"tp":"evt:status","m":0}',
            '{"tp":"evt:status","ct":false}',
            '{"tp":"evt:status","ct":"93"}',
            '{"tp":"evt:status","ct":NaN}',
            '{"tp":"evt:status","pr":1e999}',
        ):
            with self.subTest(frame=frame):
                self.assertIsNone(decode_status(frame, MachineStatus()))

    def test_one_invalid_measurement_does_not_discard_valid_sibling(self) -> None:
        """Apply a valid measurement even if another field in the frame is invalid."""
        self.assertEqual(
            decode_status('{"tp":"evt:status","ct":90,"pr":true}', MachineStatus(93, 2)),
            MachineStatus(90.0, 2),
        )

    def test_snapshots_are_immutable(self) -> None:
        """Prevent consumers from mutating a published snapshot."""
        with self.assertRaises(FrozenInstanceError):
            MachineStatus().temperature_c = 99  # type: ignore[misc]
