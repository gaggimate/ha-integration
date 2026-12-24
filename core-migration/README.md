# GaggiMate for Home Assistant Core

This snapshot is not a HACS release. It is excluded from the Python distributions and does not sync with a Core checkout. Install the local client in the Core environment first; the pinned development version is not on PyPI.

## Local setup

Copy `homeassistant/components/gaggimate/` and `tests/components/gaggimate/` into the matching paths in a clean Core checkout. Register `homeassistant.components.gaggimate.*` in `.strict-typing` and use Core's generators to refresh integration metadata, Zeroconf, requirements and typing configuration. Regenerate English translations with `python3 -m script.translations develop --integration gaggimate`.

## Run the snapshot tests

From `core-migration/`, with a sibling `core` checkout and its configured development environment:

```sh
PYTHONPATH=../../core ../../core/.venv-gaggimate/bin/python -B run_tests.py --adapter-coverage -q
```

Omit `--adapter-coverage` to skip the statement and branch coverage checks (95% overall and 100% for `config_flow.py`). This loads the local client and a temporary copy of this adapter, using `strings.json` as English test translations. It does not modify Core or validate generated files. Run Hassfest, translation generation and the native test suite again in the Core checkout before submission.

## SonarCloud findings on Home Assistant hooks

- `python:S1172`: Home Assistant supplies `config` to `async_setup` even for config-entry-only integrations. It also supplies `hass` to `async_get_config_entry_diagnostics` and all eight platform `async_setup_entry` hooks, which use the entry's runtime data instead. Keep the parameter names and positions for caller compatibility.
- `python:S7503`: Home Assistant awaits `async_setup`, `async_migrate_entry` and `async_get_config_entry_diagnostics`. Service registration, registry checks and reading cached diagnostics currently need no I/O. Keep these hooks as coroutines without adding artificial suspension points.

## Add or remove a machine

1. Use display firmware supporting `req:identity` for new entries. Connect the machine to a network reachable from Home Assistant and confirm its web interface is accessible.
2. In your local Home Assistant development checkout, open **Settings → Devices & services → Add integration → GaggiMate**.
3. Enter the machine's IP address or resolvable hostname as **Host** and the web interface port as **Port** (default `80`). Do not enter a URL or a path.

To remove it, open its entry in **Settings → Devices & services**, open the entry menu, and choose **Delete**. This only removes it from Home Assistant; it does not change settings or delete shots on the machine.

## Upgrade an existing HACS installation

1. Make a full Home Assistant backup, including the registries. Record your machine address and any customized entity IDs. Verify the address still belongs to your machine and pause control automations.
2. Only on a Core build containing this integration and its client, remove the HACS custom integration files (`custom_components/gaggimate`) so they no longer override Core. **Do not delete the entry in Devices & services or add it again.** Restart Home Assistant.
3. Review automations that use select values: for example, `Hot Water` is now `hot_water` and the update channels are `latest` and `nightly`. Check that the existing `gaggimate` entry, device, entity IDs, names and disabled settings are intact. Check temperature before enabling controls. Capability-dependent entities can wait for telemetry. The old temperature, pressure, tank level and scale connection keys remain in use. The two old firmware availability sensors remain alongside the new binary sensors for existing automations.
4. If migration reports conflicting identifiers, do not merge entries or edit `.storage`. Check for duplicates using the same host, even on different ports. To roll back, restore the pre-upgrade backup and original integration together; the old code does not understand version 2.

## Discovery and address changes

With [firmware PR #1126](https://github.com/jniebuhr/gaggimate/pull/1126), Home Assistant sends `req:identity` and reads the persistent display UUID from `res:identity` with the matching `rid`. OTA settings are requested separately. Manual setup and Zeroconf check this ID and live temperature on the same WebSocket. A new machine needs confirmation. For a known UUID, Home Assistant can update the host and port automatically only after the advertised `_gaggimate._tcp.local.` TXT `id` matches the live response. Manual aliases do not change the saved endpoint.

Home Assistant checks the saved UUID on every connection. If it disappears (for example after a firmware downgrade) or changes after clearing the display's NVS identity, the entry stays unavailable. Check the address and restore the expected firmware or identity before resuming automations. A replacement installation is a different device. UUIDs are not authentication: use a trusted network.

Older firmware that ignores `req:identity` still works **only for existing entries** without a saved UUID. Do not remove these entries: new setup requires a valid UUID. An explicit `device_identity_unavailable` error or invalid response blocks setup and triggers a retry for an existing entry. Discovery without a valid TXT ID only suggests the first machine; add others manually. Reserve the address and verify it before upgrading: the first successful identity check binds the existing entry to the display at that address. No address changes are inferred from a hostname alone.

Use **Settings → Devices & services → GaggiMate → Reconfigure** to change the host or port. Home Assistant checks the saved UUID and live telemetry before reloading the same entry. For a legacy entry, upgrade the display and reconnect at its original address first. Check **Settings → System → Repairs** for identity or migration problems. Correct the cause and retry; recovery clears the issue automatically.

## Measurements and updates

| Sensor | What it reports |
| --- | --- |
| Temperature | Current machine temperature in °C. |
| Pressure | Current pressure in bar, only when the device reports that capability. Disabled by default because readings can change frequently. Enable it from the machine's entity list if needed. |

Measurements arrive over a local WebSocket. Home Assistant does not poll. Sensors become unavailable if the stream fails and recover when valid measurements return. Use the temperature sensor in a dashboard, or create a notification when the temperature stays above your chosen threshold for a few minutes. The sensor alone does not establish that the machine is ready to brew. Enable the pressure sensor if you want to graph pressure during a shot.

## Controls and actions

- Use the mode and profile selectors, temperature and grind setpoints, and switches for standby, grinding and the separate steam heater when supported. The tare button applies only to a built-in wired scale.
- Brew and flush buttons operate the machine. A normal brew request does not override warnings. Confirming a pending brew explicitly overrides them. Flush Stop releases hold-to-flush; it does not shorten a timed flush. Backflush and descaling start buttons are disabled by default.
- Shot and machine event entities report saved and finished shots, Bluetooth scale disconnects and autotune outcomes.
- The update entities install the firmware offered by the selected channel. Arbitrary version selection and backup are not supported.
- The admin-only `gaggimate.trim_shot_history` action permanently deletes old shots from each loaded machine. Set `max_shots` to the number to retain. `keep_annotated` now defaults to `true`, including for existing automations that omit it. Set it to `false` only if you intend to delete annotated shots too. When enabled, annotated shots and shots with unreadable notes are protected and do not count toward the limit. Notes are checked again before each deletion, but the firmware does not offer an atomic check-and-delete operation. Avoid editing shots during trimming. Losing the connection stops trimming for that machine; completed deletions cannot be undone.

## Troubleshooting and known limitations

- If setup cannot connect, check that the web interface is reachable **from the Home Assistant host** and verify the host and port. If a `.local` hostname does not resolve there, use the IP address with a DHCP reservation.
- If history trimming reports unreadable notes, check the affected shots in the machine's web interface. [Firmware v1.10.0](https://github.com/jniebuhr/gaggimate/blob/v1.10.0/src/display/plugins/ShotHistoryPlugin.cpp#L669-L676) can return `notes: null` both when no notes file exists and when it cannot open the file. With `keep_annotated` enabled, these shots are retained and trimming reports a failure. An explicit empty object (`{}`) is different: it confirms empty notes. Do not disable annotation protection just to suppress this error.
- If pressure is absent, check whether the device supports it and whether the entity is disabled. A reading of 0 bar is not a detection failure.
- For a support report, download diagnostics from the integration menu. The report contains connection and pressure-capability flags, not addresses or raw telemetry.
- Setup checks normalized host and port and known legacy discovery names. New entries also require a unique UUID. Legacy entries that have never connected to compatible firmware cannot yet be correlated with other aliases.

## Registry compatibility and discovery

The reference is HACS commit `6e3e45d` (`HEAD^` of the original prototype). Its `config_flow.py` used the entered host or the Zeroconf hostname for the entry unique ID, but `entity.py` and all eight platforms used the literal connection host. The manifest advertised `_gaggimate._tcp.local.`; that historical declaration is not proof that every firmware broadcasts it.

Version 2 migrates locally before connecting. For v1, it checks the entry's own device and entity registry prefixes. With no registry evidence, a non-null entry unique ID indicates HACS; the v1 Core prototype had none. Missing ports default to 80. The `legacy_host` field freezes the original HACS namespace, not a hardware identifier. Existing Core prototype entries keep their entry ID as registry prefix. Learning a UUID updates only the config entry unique ID. New entries use the UUID for device and entity IDs. Mixed or unknown prefixes and conflicting legacy host claims require investigation rather than a registry rewrite. No registry rows are renamed or deleted.

## Hardware validation

The adapter at `253bf4d` was tested in an isolated Home Assistant test instance using locally built and installed wheels for Core `2027.1.0.dev0` and `gaggimate-client` `0.1.0.dev0`. The machine was a Gaggia Classic E24 with GaggiMate Pro Rev 1.0, display and controller firmware `v1.10.0`, and a Bluetooth scale.

- **Lifecycle:** config flow, setup, all eight entity platforms, diagnostics, enabling disabled sensors, WebSocket reconnect, reload and unload.
- **Controls:** standby and brew, profile selection, temperature adjustment and restoration, manual brew start/stop, automatic shot completion and a five-second timed flush. The flush warning cleared afterward.
- **Mode changes:** the display confirmed steam (145 °C setpoint), hot water (100 °C) and return to brew (93 °C). The pump briefly ran automatically after leaving steam. These tests checked mode selection, not dispensing through the wand.
- **Measurements and events:** the scale, firmware, client and Core sensor agreed on 40.2 g after the flush. Core received `shot_finished` and `shot_saved`; the new shot appeared in the history index. Recent shots and notes were also read successfully.
- **Firmware:** the stable-channel check returned `1.10.0`. The machine can initially report an empty version; the sensor should show `unknown` until a result arrives.

Firmware installation, switching to nightly, cleaning cycles, deleting shots, warning confirmation, deliberate scale disconnection and hold-to-flush release were not verified on hardware. No grinder, wired scale or dual-boiler hardware was tested.

## Remaining upstream work

Publish the Apache-2.0 client from a public tagged CI release. Add the Core brand assets and submit the [user documentation draft](docs/gaggimate.markdown) to the Home Assistant website repository. Validate discovery on real firmware and test the upgrade on a backed-up HACS instance. Test UUID persistence and rediscovery on hardware running the new firmware. See [the quality checklist](homeassistant/components/gaggimate/quality_scale.yaml) for the detailed checklist.
