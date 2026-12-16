"""Decode the binary and legacy GaggiMate shot indices."""

from struct import Struct
from typing import cast

from .exceptions import GaggiMateDeviceError
from .models import ShotRecord

_HEADER = Struct("<4sHHI20x")
_ENTRY = Struct("<IIIHBB32s48sHHH26x")


def parse_shot_index(data: bytes | bytearray) -> list[ShotRecord]:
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
    for entry in _ENTRY.iter_unpack(memoryview(data)[_HEADER.size : end]):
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
                # Like the firmware dashboard, treat zero index weight as unavailable.
                final_weight_g=weight / 10 if weight else None,
                profile_id=_fixed_string(pid),
                profile_name=_fixed_string(name),
                average_temperature_c=temp / 10 if temp else None,
                max_pressure_bar=pressure / 10 if pressure else None,
                average_flow_ml_s=flow / 100 if flow else None,
            )
    return list(shots.values())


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
        fields = [
            record.get("timestamp", 0),
            record.get("duration", 0),
            record.get("rating", 0),
            record.get("flags", 0),
        ]
        numbers: list[int] = []
        for value in fields:
            if type(value) is int:
                numbers.append(value)
            elif (
                isinstance(value, str)
                and value.isascii()
                and value.isdecimal()
                and len(value) <= 20
            ):
                numbers.append(int(value))
            else:
                raise GaggiMateDeviceError("Invalid legacy shot metadata")
        timestamp, duration, rating, flags = numbers
        shot = ShotRecord(identifier, timestamp, duration, rating, flags)
        if not shot.flags & 2:
            records.append(shot)
    return records


def _fixed_string(value: bytes) -> str | None:
    return value.split(b"\0", 1)[0].decode("utf-8", errors="replace") or None
