"""Shot history API over HTTP and WebSocket."""

from ._history import parse_legacy_history, parse_shot_index
from ._http import download, http_url
from ._protocol import parse_notes
from ._transport import Transport
from .exceptions import GaggiMateDeviceError
from .models import ShotRecord


class ShotCommands(Transport):
    async def get_history_notes(self, shot_id: int | str) -> dict[str, object]:
        """Fetch annotations associated with a shot."""
        result = await self._request("req:history:notes:get", id=str(shot_id))
        # History trimming must distinguish a confirmed empty object from missing data.
        if result.get("notes") is None:
            raise GaggiMateDeviceError("Missing shot notes in device response")
        return parse_notes(result["notes"])

    async def delete_history_item(self, shot_id: int | str) -> None:
        """Permanently delete the specified shot."""
        await self._request("req:history:delete", id=str(shot_id))

    async def fetch_history(self) -> list[ShotRecord]:
        """Fetch the binary shot index, falling back only when it is not exposed."""
        records = await self._fetch_binary_history()
        return records if records is not None else await self._fetch_legacy_history()

    async def fetch_recent_shots(self, limit: int = 8) -> list[ShotRecord]:
        """Fetch newest shots, falling back to the full index on older firmware."""
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("Recent-shot limit must be an integer from 1 to 50")
        url = http_url(self._url, "/api/history/recent.bin").with_query(limit=limit)
        data = await download(self._session, url, limit=32 + 128 * 50)
        if data is not None:
            return parse_shot_index(data, newest_first=True)[:limit]

        records = await self._fetch_binary_history()
        if records is not None:
            # The firmware's recent endpoint walks the stored index backwards.
            return records[-limit:][::-1]
        records = await self._fetch_legacy_history()
        numeric = [(record, _numeric_id(record.id)) for record in records]
        if all(identifier is not None for _, identifier in numeric):
            numeric.sort(key=lambda item: item[1] or 0, reverse=True)
            return [record for record, _ in numeric[:limit]]
        # Opaque IDs carry no reliable order; retain wire order for timestamp ties.
        return sorted(records, key=lambda shot: shot.timestamp, reverse=True)[:limit]

    async def _fetch_binary_history(self) -> list[ShotRecord] | None:
        url = http_url(self._url, "/api/history/index.bin")
        data = await download(self._session, url, limit=2 * 1024 * 1024)
        return parse_shot_index(data) if data is not None else None

    async def _fetch_legacy_history(self) -> list[ShotRecord]:
        result = await self._request("req:history:list")
        return parse_legacy_history(result.get("history"))


def _numeric_id(value: int | str) -> int | None:
    if isinstance(value, int):
        return value
    if value.isascii() and value.isdecimal() and len(value) <= 20:
        return int(value)
    return None
