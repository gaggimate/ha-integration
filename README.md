# GaggiMate Python client

Local GaggiMate protocol client for a future Home Assistant Core integration. It uses the documented [GaggiMate WebSocket API](https://github.com/jniebuhr/gaggimate/blob/master/docs/websocket-api.yaml).
It does not import Home Assistant. A single background reader routes telemetry, events and
request replies. Opening the client does not send application commands. Changes in the reported update
flag can trigger a read-only firmware-settings refresh.
This branch is **not a HACS installation or update**. It contains the client and a separate
Core migration snapshot. Do not replace the live HACS distribution with this branch.

## Installation

`gaggimate-client` is a development build. From the client checkout, run
`python3.14 -m pip install .` in a virtual environment. Import `gaggimate_client`;
the wheel includes inline type annotations and the PEP 561 `py.typed` marker.

Python 3.14 or newer is required. The only direct runtime dependencies are
`aiohttp>=3.14.5,<4` for HTTP and WebSocket traffic and `yarl>=1.25.1,<2` for URLs.
Home Assistant and the `dev` extra are not required to use the client.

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

A WebSocket write times out after five seconds. Delivery is then uncertain: close the client,
reconnect and check the machine before taking further action. Never automatically replay
control commands. HTTP downloads have a 30-second total limit, with separate bounds for
connection acquisition (10 s), socket connection (5 s) and read inactivity (10 s). Shorter
session limits are preserved.

## Device API

- `status_updates()` yields typed temperature and pressure snapshots. `status_fields` exposes
  the latest merged firmware fields for consumers that need more than these measurements.
  `snapshots()` also surfaces status-only updates, profiles, pending brew confirmation and
  firmware progress. Use it for the coordinator: it handles status staleness and the
  firmware-update grace period; reconnection remains the caller’s responsibility.
  For operations spanning multiple requests, check `connected` and compare
  `connection_generation` with its starting value before acting on earlier responses.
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
  duplicate labels in `snapshot.profiles` are disambiguated by ID. `get_profile()` loads
  full details on demand.
- `tare_scale()` sends `req:scale:tare` for the built-in wired scale. The firmware does not
  acknowledge it. This command does not tare Bluetooth scales; automatic Bluetooth tare at
  brew start is a separate firmware behavior. No manual Bluetooth tare API was found in the
  tested firmware (`v1.10.0`).
- `fetch_device_id()` sends `req:identity` on the open WebSocket and accepts only a
  `res:identity` with the matching request ID. It returns a lowercase installation UUIDv4.
  Silence for three seconds returns `None` for legacy firmware. Invalid replies and explicit
  `device_identity_unavailable` errors raise `GaggiMateDeviceError`. An ID is not authentication.
- `fetch_scale_info()` reads optional Bluetooth diagnostics without exposing scale identifiers.
  Snapshots expose `sd_card_present`, `headless`, and the latest `hardware_scale` readings.
  High-frequency load-cell frames update that latest reading without filling the event queue.

This is not yet a drop-in replacement for the HACS coordinator. HA-specific availability,
retry, entity mapping, and history retention policy remain in the adapter. Command behavior
must be verified across supported firmware before switching a live installation to the package.

## Development


```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m coverage run -m unittest discover -s tests
.venv/bin/python -m coverage report
.venv/bin/python -m ruff check .
.venv/bin/python -m mypy
.venv/bin/pyright --pythonpath .venv/bin/python
.venv/bin/python -m build
.venv/bin/python -m twine check --strict dist/*
.venv/bin/python .github/check_dist.py
```

Tests use synthetic WebSocket messages and a loopback fake device. No real device is
needed. CI enforces 95% combined statement and branch coverage, then tests the built wheel
without `PYTHONPATH`. Start with a clean `dist/` directory. The hash-locked `requirements.txt`
is for Linux CI, not for installing the client.

The suite includes Hypothesis-generated protocol data, concurrent requests, cancellation,
12,288 telemetry frames plus 1,536 events under backpressure, and 50 disconnect cycles.
It checks that reader tasks, sockets and queued data are released. This is accelerated
simulation, not a long-running hardware or process-memory test.

## Dependency maintenance

On the default branch, Dependabot checks pip and Actions weekly. The audit workflow checks
both `requirements.txt` and the Linux-only tooling lock `requirements-audit.txt`
against public vulnerability advisories weekly, on dependency PRs and on
manual dispatch. It sends package names and versions to PyPI, not device data. Enable
Dependabot alerts and security updates separately in GitHub. Review compatibility with
Core's aiohttp and yarl pins before merging updates. Regenerate hashes with a stable uv:

```sh
printf '%s\n' 'hatchling>=1.33.0' | uv pip compile pyproject.toml - --extra dev --python-version 3.14 --python-platform x86_64-manylinux_2_28 --only-binary :all: --generate-hashes -o requirements.txt
```

## Release checklist

Publication is disabled by default. A push, PR, tag alone or GitHub prerelease cannot publish.

1. Confirm the package name, repository, maintainers and rights to distribute the client
   under Apache-2.0 with the project owners. Add confirmed authors or maintainers and verify that the
   Repository and Source URLs match the publishing repository. Review the release notes and remove prototype wording before release.
2. Set the same stable `X.Y.Z` version in `pyproject.toml` and the Core manifest. Run CI.
   Never merge this client-only layout over an active HACS distribution.
3. Configure the GitHub `pypi` environment with required reviewers and protected release tags.
   Register the exact owner, repository, `release.yml` workflow and `pypi` environment as a
   PyPI Trusted Publisher. Do not add a PyPI token. Only then enable the repository variable
   `ENABLE_PYPI_PUBLISH=true`.
4. Publish a GitHub Release for `vX.Y.Z` from the reviewed commit. CI checks the tag and
   metadata and uploads the tested distributions. Approve the separate environment job to
   publish those artifacts via OIDC. Verify the PyPI files before submitting the Core pin.
   Disable the variable again to suspend future publication.

## License

Copyright © 2026 GaggiMate.

The Python client is licensed under the [Apache License, Version 2.0](LICENSE).
This license does not apply to the GaggiMate firmware.
