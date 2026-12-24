"""Decode the binary and legacy GaggiMate shot indices."""

from struct import Struct
from typing import cast

from .exceptions import GaggiMateDeviceError
from .models import ShotRecord

_HEADER = Struct("<4sHHI20x")
_ENTRY = Struct("<IIIHBB32s48sHHH26x")


def _scaled_measurement(value: int, divisor: int) -> float | None:
    # The firmware uses zero for unavailable index measurements.
    return value / divisor if value else None


def parse_shot_index(data: bytes | bytearray, *, newest_first: bool = False) -> list[ShotRecord]:
    """Decode a firmware v1 index or reject an unsupported or truncated index."""
    if len(data) < _HEADER.size:
        raise GaggiMateDeviceError("Shot index header is truncated")
    magic, version, entry_size, count = _HEADER.unpack_from(data)
    if magic != b"SIDX" or version != 1 or entry_size != _ENTRY.size:
        raise GaggiMateDeviceError("Unsupported shot index format")
    end = _HEADER.size + count * entry_size
    if len(data) < end:
        raise GaggiMateDeviceError("Shot index is truncated")
    shots: dict[int, ShotRecord] = {}
    entries = _ENTRY.iter_unpack(memoryview(data)[_HEADER.size : end])
    # Replay revisions and tombstones oldest first, even for the bounded recent index.
    for entry in reversed(list(entries)) if newest_first else entries:
        shot_id, timestamp, duration, weight, rating, flags, pid, name, temp, pressure, flow = entry
        if flags & 2:
            shots.pop(shot_id, None)
        else:
            shots[shot_id] = ShotRecord(
                shot_id,
                timestamp,
                duration,
                rating,
                flags,
                final_weight_g=_scaled_measurement(weight, 10),
                profile_id=_fixed_string(pid),
                profile_name=_fixed_string(name),
                average_temperature_c=_scaled_measurement(temp, 10),
                max_pressure_bar=_scaled_measurement(pressure, 10),
                average_flow_ml_s=_scaled_measurement(flow, 100),
            )
    return list(reversed(shots.values())) if newest_first else list(shots.values())


def _legacy_integer(value: object) -> int:
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and len(value) <= 20 and value.isascii() and value.isdecimal():
        return int(value)
    raise GaggiMateDeviceError("Invalid legacy shot metadata")


def parse_legacy_history(data: object) -> list[ShotRecord]:
    """Parse legacy JSON shot records into the same representation as the binary index."""
    if not isinstance(data, list):
        raise GaggiMateDeviceError("Invalid legacy shot list")
    records: list[ShotRecord] = []
    for item in cast(list[object], data):
        if not isinstance(item, dict):
            raise GaggiMateDeviceError("Invalid legacy shot record")
        record = cast(dict[str, object], item)
        identifier = record.get("id")
        if not (type(identifier) is int or (isinstance(identifier, str) and identifier)):
            raise GaggiMateDeviceError("Invalid legacy shot ID")
        shot = ShotRecord(
            identifier,
            _legacy_integer(record.get("timestamp", 0)),
            _legacy_integer(record.get("duration", 0)),
            _legacy_integer(record.get("rating", 0)),
            _legacy_integer(record.get("flags", 0)),
        )
        if not shot.flags & 2:
            records.append(shot)
    return records


def _fixed_string(value: bytes) -> str | None:
    return value.split(b"\0", 1)[0].decode("utf-8", errors="replace") or None
