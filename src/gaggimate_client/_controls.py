"""Machine commands, relative adjustments and operational safeguards."""

import asyncio
from math import isfinite
from typing import Literal, cast

from ._protocol import decode_profile, parse_profile_summaries
from ._state import Connection, process_active
from ._transport import Transport
from .exceptions import GaggiMateDeviceError, GaggiMateTimeoutError
from .models import ProfileSummary

_GRIND_TARGET_TIMEOUT = 60
_GRIND_TARGET_SETTLE = 1.5
_GRIND_TARGET_STALL = 3.0
_STEAM_TOGGLE_SETTLE = 3.0
_TEMPERATURE_SETTLE = 3.0


class MachineControls(Transport):
    async def list_profiles(self) -> dict[str, str]:
        """Return profile labels mapped to their firmware IDs (last label wins)."""
        return {profile.label: profile.id for profile in await self.list_profile_summaries()}

    async def list_profile_summaries(self) -> list[ProfileSummary]:
        """Return compact profiles in firmware order without collapsing duplicate labels."""
        result = await self._request("req:profiles:list", minimal=True)
        return parse_profile_summaries(result.get("profiles"))

    async def get_profile(self, profile_id: str) -> dict[str, object]:
        """Fetch one complete brew profile without changing the selection."""
        result = await self._request("req:profiles:load", id=profile_id)
        return decode_profile(result.get("profile"))

    async def select_profile(self, profile_id: str) -> None:
        """Request selection of an existing profile."""
        await self._request("req:profiles:select", id=profile_id)

    async def tare_scale(self) -> None:
        """Request a tare of the built-in wired scale, not a Bluetooth scale.

        The firmware does not acknowledge the command, so returning does not
        confirm that the scale was zeroed.
        """
        await self._command("req:scale:tare")

    async def start_flush(self) -> None:
        """Request a flush and wait for the firmware's response."""
        await self._request_success("req:flush:start")

    async def stop_flush(self) -> None:
        """Request a stop for an active hold-to-flush operation."""
        await self._request_success("req:flush:stop")

    async def cancel_brew_confirmation(self) -> None:
        """Decline a pending brew confirmation."""
        await self._command("req:brew:confirm:cancel")

    async def stop_brew(self) -> None:
        """Ask the firmware to deactivate the current process."""
        await self._command("req:process:deactivate")

    async def clear_process(self) -> None:
        """Clear the finished process state."""
        await self._command("req:process:clear")

    def _require_ready(self) -> None:
        connection = self._require_connection()
        self._require_fresh_status(connection)
        system = connection.fields.get("sys")
        if system is None:
            return
        if not isinstance(system, dict):
            raise GaggiMateDeviceError("Controller state is unknown")
        details = cast(dict[str, object], system)
        state = details.get("s")
        if state not in (None, "ready"):
            raise GaggiMateDeviceError(
                f"GaggiMate is not ready: {state} {details.get('m', '')}".rstrip()
            )

    async def start_brew(self, *, ignore_warnings: bool = False) -> None:
        """Start a brew; firmware may emit a confirmation event rather than start."""
        if type(ignore_warnings) is not bool:
            raise ValueError("ignore_warnings must be a boolean")
        self._require_ready()
        if ignore_warnings:
            await self._command("req:process:activate", ignoreWarnings=True)
        else:
            await self._command("req:process:activate")

    async def set_mode(self, mode: int) -> None:
        """Request a machine mode from standby (0) through grind (4)."""
        if type(mode) is not int or not 0 <= mode <= 4:
            raise ValueError("Invalid machine mode")
        self._require_ready()
        await self._command("req:change-mode", mode=mode)

    async def start_cleaning(self, kind: Literal["backflush", "descaling"]) -> None:
        """Request a cleaning cycle; firmware may require brew confirmation."""
        if kind not in ("backflush", "descaling"):
            raise ValueError("Invalid cleaning cycle")
        self._require_ready()
        await self._request_success(f"req:cleaning:{kind}:start")

    async def complete_cleaning(self, kind: Literal["backflush", "descaling"]) -> None:
        """Mark a cleaning cycle complete and reset its schedule."""
        if kind not in ("backflush", "descaling"):
            raise ValueError("Invalid cleaning cycle")
        await self._request_success(f"req:cleaning:{kind}:complete")

    async def _request_success(self, kind: str) -> None:
        result = await self._request(kind)
        if result.get("success") is not True:
            raise GaggiMateDeviceError(f"Invalid acknowledgement for {kind}: expected success=true")

    async def set_temperature(self, target_c: float) -> None:
        """Adjust the setpoint using the firmware's one-degree steps."""
        if not isfinite(target_c):
            raise ValueError("Temperature must be finite")
        connection = self._require_connection()
        async with connection.control_lock:
            self._require_fresh_status(connection)
            current = _numeric(connection.fields.get("tt"))
            if current is None:
                raise GaggiMateDeviceError("Target temperature is unknown")
            delta = round(target_c - current)
            if abs(delta) > 150:
                raise ValueError("Temperature change is too large")
            clock = asyncio.get_running_loop().time
            if connection.temperature_pending is not None:
                expected, until = connection.temperature_pending
                if current != expected and clock() < until:
                    if current + delta == expected:
                        return
                    raise GaggiMateDeviceError("Temperature adjustment is pending")
                connection.temperature_pending = None
            kind = "req:raise-temp" if delta > 0 else "req:lower-temp"
            direction = 1 if delta > 0 else -1
            for sent in range(1, abs(delta) + 1):
                await self._send(connection, {"tp": kind})
                # Cancellation may interrupt the sequence; only guard steps already sent.
                connection.temperature_pending = (
                    current + direction * sent,
                    clock() + _TEMPERATURE_SETTLE,
                )
                await asyncio.sleep(0.05)

    async def set_steam_heater(self, enabled: bool) -> None:
        """Toggle the steam heater only when the reported or pending state differs."""
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean")
        connection = self._require_connection()
        async with connection.control_lock:
            self._require_fresh_status(connection)
            state = connection.fields.get("sa")
            if not isinstance(state, bool):
                raise GaggiMateDeviceError("Steam heater state is unknown")
            now = asyncio.get_running_loop().time()
            if connection.steam_pending is not None:
                requested, until = connection.steam_pending
                if state == requested or now >= until:
                    connection.steam_pending = None
                else:
                    state = requested
            if enabled == state:
                return
            if connection.fields.get("m") == 0:
                raise GaggiMateDeviceError("Steam heater cannot toggle in standby")
            await self._send(connection, {"tp": "req:steam:toggle"})
            connection.steam_pending = (enabled, now + _STEAM_TOGGLE_SETTLE)

    async def set_grinding(self, enabled: bool) -> None:
        """Start or stop grinding without interrupting a brew or other process."""
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean")
        connection = self._require_connection()
        self._require_fresh_status(connection)
        active = connection.fields.get("gact")
        if type(active) is not int or active not in (0, 1):
            raise GaggiMateDeviceError("Grinder state is unknown")
        if bool(active) == enabled:
            return
        if enabled:
            self._require_ready()
            if process_active(connection, exclude_grind=True):
                raise GaggiMateDeviceError("Another process is running")
        elif process_active(connection, exclude_grind=True):
            return
        kind = "req:grind:activate" if enabled else "req:grind:deactivate"
        await self._send(connection, {"tp": kind})

    async def set_grind_by_weight(self, enabled: bool) -> None:
        """Select a weight-based or time-based grind target."""
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean")
        connection = self._require_connection()
        async with connection.control_lock:
            self._require_fresh_status(connection)
            current = connection.fields.get("gt")
            if type(current) is not int or current not in (0, 1):
                raise GaggiMateDeviceError("Grind target type is unknown")
            if current != int(enabled):
                await self._send(
                    connection, {"tp": "req:change-grind-target", "target": int(enabled)}
                )

    async def set_grind_target(self, kind: Literal["duration", "weight"], value: float) -> None:
        """Adjust the selected grind target in seconds or grams using relative steps."""
        if kind not in ("duration", "weight") or not isfinite(value):
            raise ValueError("Invalid grind target")
        weight = kind == "weight"
        key, scale, step, high = ("gtv", 1, 0.5, 250) if weight else ("gtd", 1000, 1.0, 300)
        connection = self._require_connection()
        async with connection.control_lock:
            self._require_fresh_status(connection)
            start = _grind_value(connection, int(weight), key) / scale
            steps = round((min(max(value, 5), high) - start) / step)
            if not steps:
                return
            try:
                async with asyncio.timeout(_GRIND_TARGET_TIMEOUT):
                    await self._step_grind(
                        connection, key, scale, int(weight), start + steps * step, steps
                    )
            except TimeoutError as err:
                raise GaggiMateTimeoutError("Timed out adjusting grind target") from err

    async def _step_grind(
        self, connection: Connection, key: str, scale: int, mode: int, end: float, steps: int
    ) -> None:
        clock = asyncio.get_running_loop().time
        observed = _grind_value(connection, mode, key) / scale
        moved = clock()
        kind = "req:raise-grind-target" if steps > 0 else "req:lower-grind-target"
        for _ in range(abs(steps)):
            self._require_fresh_status(connection)
            value = _grind_value(connection, mode, key) / scale
            if (steps > 0 and value >= end) or (steps < 0 and value <= end):
                return
            if value != observed:
                observed, moved = value, clock()
            if clock() - moved > _GRIND_TARGET_STALL:
                raise GaggiMateDeviceError("Grind target stopped moving")
            await self._send(connection, {"tp": kind})
            await asyncio.sleep(0.05)
        try:
            async with asyncio.timeout(_GRIND_TARGET_SETTLE):
                while _grind_value(connection, mode, key) / scale != end:
                    if connection.failure is not None:
                        raise connection.failure
                    await connection.change.wait()
        except TimeoutError:
            return


def _numeric(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        result = float(value)
    except OverflowError:
        return None
    return result if isfinite(result) else None


def _grind_value(connection: Connection, mode: int, key: str) -> float:
    target_type = connection.fields.get("gt")
    if type(target_type) is not int or target_type != mode:
        raise GaggiMateDeviceError("Grind target type does not match the request")
    current = _numeric(connection.fields.get(key))
    if current is None:
        raise GaggiMateDeviceError("Grind target is unknown")
    return current
