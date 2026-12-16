"""Errors raised by the GaggiMate client."""


class GaggiMateError(Exception):
    """Base exception for client communication errors."""


class GaggiMateConnectionError(GaggiMateError):
    """The WebSocket connection could not be opened or was lost."""


class GaggiMateTimeoutError(GaggiMateConnectionError):
    """Connecting or waiting for usable telemetry exceeded its deadline."""


class GaggiMateDeviceError(GaggiMateError):
    """The device rejected a command or returned invalid data."""
