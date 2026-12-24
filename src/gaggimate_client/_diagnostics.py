"""Read-only scale diagnostics from HTTP and WebSocket telemetry."""

import json
from typing import cast

from ._http import download, http_url
from ._transport import Transport
from .exceptions import GaggiMateDeviceError
from .models import ScaleInfo


class Diagnostics(Transport):
    async def fetch_scale_info(self) -> ScaleInfo | None:
        """Fetch Bluetooth scale diagnostics, or None if the endpoint is unavailable."""
        data = await download(self._session, http_url(self._url, "/api/scales/info"), limit=8192)
        if data is None:
            return None
        try:
            decoded: object = json.loads(data)
        except (ValueError, RecursionError) as err:
            raise GaggiMateDeviceError("Invalid Bluetooth scale response") from err
        if not isinstance(decoded, dict):
            raise GaggiMateDeviceError("Invalid Bluetooth scale response")
        fields = cast(dict[str, object], decoded)
        connected, name, rssi, battery = (
            fields.get("connected"),
            fields.get("name"),
            fields.get("rssi"),
            fields.get("battery"),
        )
        return ScaleInfo(
            connected if isinstance(connected, bool) else None,
            name if isinstance(name, str) and name else None,
            rssi if connected is True and type(rssi) is int and -127 <= rssi < 0 else None,
            battery if connected is True and type(battery) is int and 0 <= battery <= 100 else None,
        )
