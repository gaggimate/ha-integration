"""Bounded HTTP reads from the configured GaggiMate endpoint."""

import asyncio

from aiohttp import ClientError, ClientSession
from yarl import URL

from .exceptions import GaggiMateConnectionError, GaggiMateDeviceError, GaggiMateTimeoutError


def http_url(websocket_url: URL, path: str) -> URL:
    """Use the WebSocket endpoint's host, port and TLS policy for HTTP."""
    scheme = "https" if websocket_url.scheme == "wss" else "http"
    return websocket_url.with_scheme(scheme).with_path(path)


async def download(session: ClientSession, url: URL, *, limit: int) -> bytearray | None:
    """Read a bounded response, returning None only on HTTP 404."""
    try:
        async with (
            asyncio.timeout(30),
            session.get(url, allow_redirects=False, raise_for_status=False) as response,
        ):
            if response.status == 404:
                return None
            if response.status != 200:
                raise GaggiMateDeviceError(f"{url.path} returned HTTP {response.status}")
            if (response.content_length or 0) > limit:
                raise GaggiMateDeviceError(f"{url.path} response is too large")
            data = bytearray()
            async for chunk in response.content.iter_chunked(8192):
                if len(data) + len(chunk) > limit:
                    raise GaggiMateDeviceError(f"{url.path} response is too large")
                data.extend(chunk)
            return data
    except TimeoutError as err:
        raise GaggiMateTimeoutError(f"Timed out reading {url.path}") from err
    except (ClientError, OSError) as err:
        raise GaggiMateConnectionError(f"Could not read {url.path}") from err
