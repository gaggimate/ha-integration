# GaggiMate Python client

Local GaggiMate protocol client for a future Home Assistant Core integration. It uses the documented [GaggiMate WebSocket API](https://github.com/jniebuhr/gaggimate/blob/master/docs/websocket-api.yaml).
It does not import Home Assistant. A single background reader routes telemetry, events and
request replies. Opening the client does not send application commands. Changes in the reported update
flag can trigger a read-only firmware-settings refresh.
The existing HACS integration is not modified and does not depend on this package.

## Usage

```python
import asyncio
from contextlib import aclosing

from aiohttp import ClientSession
from gaggimate_client import GaggiMateClient


async def main() -> None:
    async with ClientSession() as session:
        client = GaggiMateClient("gaggimate.local", session=session)
        async with client, aclosing(client.status_updates()) as updates:
            status = await anext(updates)
            print(status.temperature_c, status.pressure_bar)


asyncio.run(main())
```

The caller owns the session. Opening the client connects only; the first numeric
sample confirms usable telemetry. Missing fields retain their last valid value on the
same connection. Explicit `null` clears a value, and zero is valid. Invalid fields,
unrelated events and state-only messages do not reset the telemetry deadline. Reopening
starts with an empty snapshot. The client does not retry automatically: the caller
handles availability and reconnects. Close an iterator explicitly when stopping early
if the connection will remain open. The telemetry and event queues each retain at most 64 items.

## Device API

- `status_updates()` yields typed temperature and pressure snapshots. `status_fields` exposes
  the latest merged firmware fields for consumers that need more than these measurements.
  `snapshots()` also surfaces status-only updates, profiles, pending brew confirmation and
  firmware progress. Use it for the coordinator: it handles status staleness and the
  firmware-update grace period; reconnection remains the caller’s responsibility.
- `next_event()` returns firmware events and unsolicited replies, including brew confirmation,
  shot events, and update progress. Only one event consumer should collect this queue.
- Explicit methods cover profiles, modes, temperature, brew, flush, cleaning, scale tare,
  steam heater, grinding, shot history and firmware update requests. Methods that send a
  command without a firmware acknowledgement cannot confirm physical completion.
- `fetch_recent_shots(limit=1)` reads the newest saved shot and its available aggregates:
  weight, profile, average temperature, maximum pressure, and average flow. Call it when
  handling `evt:history-shot-saved` rather than polling. If the recent endpoint returns HTTP
  404, the client tries the full binary index and then, with an open connection, the legacy
  WebSocket list. The binary fallback uses stored index order, not the device clock.
  The legacy JSON fallback sorts by ID if all IDs are numeric, or by timestamp otherwise.
  A zero binary index weight is reported as unavailable, as in the firmware dashboard.
  `fetch_history()` is also available for clients that need the full index.
  Deleting a shot requires an explicit `delete_history_item()` call; no bulk deletion is implicit.
- `list_profile_summaries()` returns typed compact profiles, preserving duplicate labels and
  the utility flag. `list_profiles()` keeps the label-to-ID mapping for existing callers;
  `get_profile()` loads full details on demand.
- `tare_scale()` sends `req:scale:tare` for the built-in wired scale. The firmware does not
  acknowledge it. This command does not tare Bluetooth scales; automatic Bluetooth tare at
  brew start is a separate firmware behavior. No manual Bluetooth tare API was found in the
  tested firmware (`v1.10.0`).
- `fetch_scale_info()` reads optional Bluetooth diagnostics without exposing scale identifiers.
  Snapshots expose `sd_card_present`, `headless`, and the latest `hardware_scale` readings.
  High-frequency load-cell frames update that latest reading without filling the event queue.

This is not yet a drop-in replacement for the HACS coordinator. HA-specific availability,
retry, entity mapping, and history retention policy remain in the adapter. Command behavior
must be verified across supported firmware before switching a live installation to the package.

## Development

This package requires Python 3.14 or newer.

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m ruff check .
.venv/bin/python -m mypy
.venv/bin/pyright --pythonpath .venv/bin/python
.venv/bin/python -m build
```

Tests use synthetic WebSocket messages and a loopback fake device. No real device is
needed. Before publishing, confirm the distribution name, license, maintainers, and
release process with the GaggiMate maintainers. No repository or PyPI release has been
created for this prototype.
