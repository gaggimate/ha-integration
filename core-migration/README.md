# Home Assistant Core migration snapshot

This folder collects the GaggiMate-specific changes for the local Core prototype. It is not a full Core checkout and is excluded from the Python package distributions.

- `homeassistant/components/gaggimate/`: integration, strings, quality-scale checklist, and documentation draft.
- `tests/components/gaggimate/`: Core tests and the diagnostics snapshot.
- `core-registration.patch`: changes to Core's generated integration metadata, requirement list, and strict-typing configuration.

## Hardware validation

The adapter at `253bf4d` was tested in an isolated Home Assistant test instance using locally built and installed wheels for Core `2027.1.0.dev0` and `gaggimate-client` `0.1.0.dev0`. The machine was a Gaggia Classic E24 with GaggiMate Pro Rev 1.0, display and controller firmware `v1.10.0`, and a Bluetooth scale.

- **Lifecycle:** config flow, setup, all eight entity platforms, diagnostics, enabling disabled sensors, WebSocket reconnect, reload and unload.
- **Controls:** standby and brew, profile selection, temperature adjustment and restoration, manual brew start/stop, automatic shot completion and a five-second timed flush. The flush warning cleared afterward.
- **Mode changes:** the display confirmed steam (145 °C setpoint), hot water (100 °C) and return to brew (93 °C). The pump briefly ran automatically after leaving steam. These tests checked mode selection, not dispensing through the wand.
- **Measurements and events:** the scale, firmware, client and Core sensor agreed on 40.2 g after the flush. Core received `shot_finished` and `shot_saved`; the new shot appeared in the history index. Recent shots and notes were also read successfully.
- **Firmware:** the stable-channel check returned `1.10.0`. The machine can initially report an empty version; the sensor should show `unknown` until a result arrives.

Firmware installation, switching to nightly, cleaning cycles, deleting shots, warning confirmation, deliberate scale disconnection and hold-to-flush release were not verified on hardware. No grinder, wired scale or dual-boiler hardware was tested.

## Local setup

The snapshot is based on Home Assistant Core commit `a92a7a3f08653b1262b854cb13d3a587447e3408`. From the repository root of a clean Core checkout at that revision, check and apply `core-registration.patch` with `git apply --check` and `git apply`, then copy the two GaggiMate directories to their matching paths. Verify that `git diff --stat` lists all five patched files and that `homeassistant/generated/integrations.json` contains `gaggimate`. Running `git apply` in a subdirectory can silently skip paths outside it. Do not apply it to the existing development checkout: it already contains these changes. Regenerate the English translation in Core with `python3 -m script.translations develop --integration gaggimate`.

Keep working and running the HA tests in the separate Core checkout. Its development environment uses the local `gaggimate-client` package; the version pinned in the prototype manifest is not published on PyPI. The copy here is for sharing and does not sync automatically. See the integration's `quality_scale.yaml` for outstanding work.
