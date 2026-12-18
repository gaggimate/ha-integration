"""Exercise malformed firmware data and bounded HTTP reads."""

import unittest
from struct import pack
from unittest.mock import patch

from aiohttp import (
    ClientError,
    ClientPayloadError,
    ClientSession,
    ClientTimeout,
    ConnectionTimeoutError,
    SocketTimeoutError,
    web,
)
from yarl import URL

from gaggimate_client import (
    DeviceSnapshot,
    FirmwareStatus,
    GaggiMateConnectionError,
    GaggiMateDeviceError,
    GaggiMateTimeoutError,
    HardwareScaleStatus,
    MachineStatus,
    ProfileSummary,
    ScaleInfo,
    ShotRecord,
)
from gaggimate_client._history import parse_legacy_history, parse_shot_index
from gaggimate_client._http import download
from gaggimate_client._machine_details import decode_machine_details
from gaggimate_client._protocol import (
    decode_hardware_scale,
    decode_profile,
    merge_measurements,
    parse_notes,
    parse_profile_summaries,
    parse_warnings,
)
from tests._device import DeviceTestCase


class ProtocolBoundaryTests(unittest.TestCase):
    """Distinguish ignored fields from rejected responses."""

    def test_numeric_overflow(self) -> None:
        """Keep valid siblings when an integer cannot fit in a float."""
        huge = 10**400
        self.assertEqual(
            merge_measurements({"ct": huge, "pr": 0}, MachineStatus(93, 8)), MachineStatus(93, 0)
        )
        self.assertEqual(
            decode_hardware_scale({"c1v": True, "c1": huge, "c2v": True, "c2": -1}),
            HardwareScaleStatus(None, -1, True, True),
        )
        self.assertIsNone(decode_machine_details({"tt": huge}).target_temperature_c)

    def test_profiles(self) -> None:
        """Reject malformed containers but skip unusable list entries."""
        with self.assertRaisesRegex(GaggiMateDeviceError, "Invalid profile list"):
            parse_profile_summaries({})
        with self.assertRaisesRegex(GaggiMateDeviceError, "Invalid brew profile"):
            decode_profile([])
        profiles = parse_profile_summaries(
            [
                None,
                {"id": "", "label": "Empty"},
                {"id": "a", "label": 1},
                {"id": "b", "label": "Shot", "utility": 1},
                {"id": "c", "label": "Shot", "utility": False},
            ]
        )
        self.assertEqual(
            profiles, [ProfileSummary("b", "Shot"), ProfileSummary("c", "Shot", False)]
        )

    def test_notes_and_warnings(self) -> None:
        """Accept absent notes but distinguish malformed notes from optional warnings."""
        self.assertEqual(parse_notes(None), {})
        self.assertEqual(parse_notes({"rating": 0}), {"rating": 0})
        with self.assertRaisesRegex(GaggiMateDeviceError, "Invalid shot notes"):
            parse_notes([])
        self.assertEqual(parse_warnings({"k": "water"}), ())
        self.assertEqual(parse_warnings([False, {"k": "water"}]), ({"k": "water"},))


class ModelBoundaryTests(unittest.TestCase):
    """Check normalized snapshot properties and process precedence."""

    def test_firmware_and_capabilities(self) -> None:
        """Keep explicit false flags distinct from missing or mistyped settings."""
        firmware = FirmwareStatus(
            {"latestVersion": " 1.2 ", "channel": "latest", "controllerUpdateAvailable": False},
            None,
            None,
            False,
        )
        self.assertEqual(firmware.latest_version, "1.2")
        self.assertEqual(firmware.update_channel, "latest")
        self.assertIs(firmware.controller_update_available, False)
        invalid = FirmwareStatus(
            {"latestVersion": " ", "channel": "beta", "controllerUpdateAvailable": 1},
            None,
            None,
            False,
        )
        self.assertIsNone(invalid.latest_version)
        self.assertIsNone(invalid.update_channel)
        self.assertIsNone(invalid.controller_update_available)
        snapshot = DeviceSnapshot(MachineStatus(), {"cp": False, "hl": 1}, {}, None, firmware)
        self.assertIs(snapshot.pressure_supported, False)
        self.assertIsNone(snapshot.headless)
        self.assertIsNone(snapshot.sd_card_present)

    def test_activity_precedence(self) -> None:
        """Prioritize grinding, then machine mode, then the active phase."""
        for mode, grinding, phase, expected in (
            (2, 1, "brew", "grinding"),
            (3, 0, "grind", "grinding"),
            (2, 0, "brew", "steaming"),
            (3, 0, "brew", "pouring_water"),
            (1, 0, "infusion", "brewing"),
            (1, 0, "unknown", "idle"),
        ):
            with self.subTest(mode=mode, grinding=grinding, phase=phase):
                details = decode_machine_details(
                    {"m": mode, "gact": grinding, "process": {"a": 1, "s": phase}}
                )
                self.assertEqual(details.activity, expected)


class HistoryBoundaryTests(unittest.TestCase):
    """Validate index dimensions and legacy record types."""

    def test_binary_format(self) -> None:
        """Reject each unsupported header field and incomplete final entries."""
        for magic, version, size in ((b"BAD!", 1, 128), (b"SIDX", 2, 128), (b"SIDX", 1, 127)):
            header = pack("<4sHHI20x", magic, version, size, 0)
            with (
                self.subTest(magic=magic, version=version, size=size),
                self.assertRaisesRegex(GaggiMateDeviceError, "Unsupported shot index format"),
            ):
                parse_shot_index(header)
        truncated = pack("<4sHHI20x", b"SIDX", 1, 128, 1) + bytes(127)
        with self.assertRaisesRegex(GaggiMateDeviceError, "Shot index is truncated"):
            parse_shot_index(truncated)

    def test_invalid_legacy_records(self) -> None:
        """Reject non-lists, non-records and ambiguous identifiers."""
        cases: tuple[tuple[object, str], ...] = (
            ({}, "list"),
            ([None], "record"),
            ([{"id": True}], "ID"),
            ([{"id": ""}], "ID"),
        )
        for data, error in cases:
            with (
                self.subTest(data=data),
                self.assertRaisesRegex(GaggiMateDeviceError, f"Invalid legacy shot {error}"),
            ):
                parse_legacy_history(data)

    def test_legacy_metadata(self) -> None:
        """Accept up to twenty ASCII digits and omit deleted shots after conversion."""
        records = parse_legacy_history(
            [{"id": "007", "timestamp": "9" * 20, "duration": "0010"}, {"id": 8, "flags": "2"}]
        )
        self.assertEqual(records, [ShotRecord("007", 10**20 - 1, 10, 0, 0)])
        for value in (True, 1.5, "", "-1", "\N{FULLWIDTH DIGIT NINE}", "0" * 21):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(GaggiMateDeviceError, "Invalid legacy shot metadata"),
            ):
                parse_legacy_history([{"id": 1, "rating": value}])


class HttpBoundaryTests(DeviceTestCase):
    """Verify optional diagnostics and transport error translation."""

    async def test_scale_responses(self) -> None:
        """Distinguish unavailable diagnostics from invalid JSON and non-object JSON."""

        async def stream(_: web.WebSocketResponse) -> None:
            self.fail("Diagnostics should not open a WebSocket")

        client = await self.command_device(stream)
        self.assertIsNone(await client.fetch_scale_info())
        for body in (b"{", b"[]"):
            with (
                self.subTest(body=body),
                patch("gaggimate_client._diagnostics.download", return_value=bytearray(body)),
                self.assertRaisesRegex(GaggiMateDeviceError, "Invalid Bluetooth scale response"),
            ):
                await client.fetch_scale_info()

    async def test_chunked_scale_limit(self) -> None:
        """Accept exactly 8192 bytes and reject one extra byte without a length header."""

        async def stream(_: web.WebSocketResponse) -> None:
            self.fail("Diagnostics should not open a WebSocket")

        async def info(_: web.Request) -> web.Response:
            response = web.Response(body=body)
            response.enable_chunked_encoding()
            return response

        body = b'{"connected":true,"rssi":-127,"battery":0}'.ljust(8192)
        client = await self.command_device(stream, routes=(web.get("/api/scales/info", info),))
        self.assertEqual(await client.fetch_scale_info(), ScaleInfo(True, None, -127, 0))
        body += b" "
        with self.assertRaisesRegex(GaggiMateDeviceError, "/api/scales/info response is too large"):
            await client.fetch_scale_info()

    async def test_download_limits_respect_session(self) -> None:
        """Apply missing bounds without weakening a caller's shorter deadlines."""
        policy = ClientTimeout(total=12, connect=2, sock_connect=30, sock_read=None)
        async with ClientSession(timeout=policy) as session:
            url = URL("https://device.invalid/api/history/index.bin")
            with patch.object(ClientSession, "get") as get:
                get.return_value.__aenter__.return_value.status = 404
                self.assertIsNone(await download(session, url, limit=1024))
            get.assert_called_once_with(
                url,
                allow_redirects=False,
                raise_for_status=False,
                timeout=ClientTimeout(total=12, connect=2, sock_connect=5, sock_read=10),
            )
            self.assertIs(session.timeout, policy)

    async def test_download_errors(self) -> None:
        """Preserve the underlying cause and identify the failing endpoint."""
        url = URL("https://device.invalid/api/scales/info")
        for cause, expected in (
            (TimeoutError(), GaggiMateTimeoutError),
            (ConnectionTimeoutError(), GaggiMateTimeoutError),
            (SocketTimeoutError(), GaggiMateTimeoutError),
            (ClientPayloadError(), GaggiMateConnectionError),
            (ClientError(), GaggiMateConnectionError),
            (OSError(), GaggiMateConnectionError),
        ):
            with (
                self.subTest(cause=cause),
                patch.object(ClientSession, "get", side_effect=cause),
                self.assertRaisesRegex(expected, url.path) as caught,
            ):
                await download(self.session, url, limit=8192)
            self.assertIs(caught.exception.__cause__, cause)
