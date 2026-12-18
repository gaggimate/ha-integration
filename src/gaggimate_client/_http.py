"""Bounded HTTP reads from the configured GaggiMate endpoint."""

import asyncio

from aiohttp import (
    ClientError,
    ClientPayloadError,
    ClientSession,
    ClientTimeout,
    ConnectionTimeoutError,
    SocketTimeoutError,
)
from yarl import URL

from .exceptions import GaggiMateConnectionError, GaggiMateDeviceError, GaggiMateTimeoutError


def http_url(websocket_url: URL, path: str) -> URL:
    """Use the WebSocket endpoint's host, port and TLS policy for HTTP."""
    scheme = "https" if websocket_url.scheme == "wss" else "http"
    return websocket_url.with_scheme(scheme).with_path(path)


def _cap(value: float | None, maximum: float) -> float:
    return min(value, maximum) if value is not None and value > 0 else maximum


def _download_timeout(session: ClientSession) -> ClientTimeout:
    # A per-request ClientTimeout replaces, rather than augments, the session defaults.
    current = session.timeout
    return ClientTimeout(
        total=_cap(current.total, 30),
        connect=_cap(current.connect, 10),
        sock_connect=_cap(current.sock_connect, 5),
        sock_read=_cap(current.sock_read, 10),
        ceil_threshold=current.ceil_threshold,
    )


async def download(session: ClientSession, url: URL, *, limit: int) -> bytearray | None:
    """Read a bounded response, returning None only on HTTP 404."""
    try:
        async with (
            asyncio.timeout(30),
            session.get(
                url,
                allow_redirects=False,
                raise_for_status=False,
                timeout=_download_timeout(session),
            ) as response,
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
    except ConnectionTimeoutError as err:
        raise GaggiMateTimeoutError(f"Timed out connecting for {url.path}") from err
    except SocketTimeoutError as err:
        raise GaggiMateTimeoutError(f"No data received in time for {url.path}") from err
    except ClientPayloadError as err:
        raise GaggiMateConnectionError(f"Invalid or incomplete response for {url.path}") from err
    except TimeoutError as err:
        raise GaggiMateTimeoutError(f"Timed out reading {url.path}") from err
    except (ClientError, OSError) as err:
        raise GaggiMateConnectionError(f"Could not read {url.path}") from err
