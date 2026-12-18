"""Check protocol invariants with generated wire data."""

import json
import unittest
from struct import pack

from hypothesis import given
from hypothesis import strategies as st

from gaggimate_client import GaggiMateDeviceError, MachineStatus
from gaggimate_client._history import parse_shot_index
from gaggimate_client._protocol import decode_message, decode_status

_finite = st.floats(allow_nan=False, allow_infinity=False)
_invalid = st.one_of(
    st.booleans(),
    st.text(),
    st.lists(st.integers(), max_size=5),
    st.dictionaries(st.text(), st.booleans(), max_size=3),
    st.sampled_from([float("nan"), float("inf"), -float("inf"), 10**400]),
)


class ProtocolProperties(unittest.TestCase):
    """Exercise malformed frames, partial updates and binary history formats."""

    @given(st.text())
    def test_untrusted_text(self, text: str) -> None:
        """Arbitrary text must be ignored or decoded into a JSON object."""
        decoded = decode_message(text)
        if decoded is not None:
            self.assertIsInstance(decoded, dict)
            self.assertEqual(decoded, json.loads(text))

    @given(_finite, _finite, _invalid, st.booleans())
    def test_bad_field_is_isolated(
        self, old: float, new: float, invalid: object, swap: bool
    ) -> None:
        """A bad measurement cannot overwrite its last value or mask a valid sibling."""
        previous = MachineStatus(old, old)
        ct, pr = (invalid, new) if swap else (new, invalid)
        wire = json.dumps({"tp": "evt:status", "ct": ct, "pr": pr})
        expected = MachineStatus(old, new) if swap else MachineStatus(new, old)
        self.assertEqual(decode_status(wire, previous), expected)
        self.assertEqual(decode_status(wire, expected), expected)

    @given(st.lists(st.tuples(st.integers(0, 15), st.booleans()), min_size=1, max_size=40))
    def test_history_tombstones(self, entries: list[tuple[int, bool]]) -> None:
        """The last record wins and truncated indices never yield partial results."""
        wire = bytearray(pack("<4sHHI20x", b"SIDX", 1, 128, len(entries)))
        expected: dict[int | str, int] = {}
        for timestamp, (identifier, deleted) in enumerate(entries):
            wire.extend(pack("<II7xB112x", identifier, timestamp, 2 if deleted else 0))
            if deleted:
                expected.pop(identifier, None)
            else:
                expected[identifier] = timestamp
        records = parse_shot_index(wire)
        self.assertEqual([(r.id, r.timestamp) for r in records], list(expected.items()))
        with self.assertRaises(GaggiMateDeviceError):
            parse_shot_index(wire[:-1])
