# Home Assistant Core migration snapshot

This folder collects the GaggiMate-specific changes for the local Core prototype. It is not a full Core checkout and is excluded from the Python package distributions.

- `homeassistant/components/gaggimate/`: integration, strings, quality-scale checklist, and documentation draft.
- `tests/components/gaggimate/`: Core tests and the diagnostics snapshot.
- `core-registration.patch`: changes to Core's generated integration metadata, requirement list, and strict-typing configuration.

## Registry compatibility and discovery

The reference is HACS commit `6e3e45d` (`HEAD^` of the original prototype). Its `config_flow.py` used the entered host or the Zeroconf hostname for the entry unique ID, but `entity.py` and all eight platforms used the literal connection host. The manifest advertised `_gaggimate._tcp.local.`; that historical declaration is not proof that every firmware broadcasts it. The registration patch includes Core's generated Zeroconf matcher.

Version 2 migrates locally before connecting. For v1, it checks the entry's own device and entity registry prefixes. With no registry evidence, a non-null entry unique ID indicates HACS; the v1 Core prototype had none. Missing ports default to 80. The `legacy_host` field freezes the original HACS namespace, not a hardware identifier. Core prototype and new entries use their entry ID. Mixed or unknown prefixes and conflicting legacy host claims require investigation rather than a registry rewrite. No registry rows are renamed or deleted. See the [operator instructions](homeassistant/components/gaggimate/README.md) before upgrading.

The client snapshot, firmware metadata and historical discovery record provide no verified immutable machine ID. Do not infer one from a model, version, address, service instance, or TXT property. Before enabling reconfiguration or discovery updates, require a stable identifier read from the machine on both endpoints, test mismatches and collisions, and preserve the existing registry namespace independently.

## Run the snapshot tests

From `core-migration/`, with a sibling `core` checkout and its configured development environment:

```sh
PYTHONPATH=../../core ../../core/.venv-gaggimate/bin/python -B run_tests.py -q
```

This loads the local client and a temporary copy of this adapter, using `strings.json` as English test translations. It does not modify Core or validate generated files. Run Hassfest, translation generation and the native test suite again in a clean patched Core checkout before submission.

### Adapter-only branch coverage

From `core-migration/`, using the same Core environment with `coverage.py` (tested with 7.18.0):

```sh
PYTHONPATH=../../core ../../core/.venv-gaggimate/bin/python -B run_tests.py --adapter-coverage -q
```

Run without test selectors for the full result. The runner starts measurement before importing the adapter and reports all Python modules in the temporary adapter package, including unimported modules. Core, the client and tests are outside that source directory. No repository coverage configuration or previous coverage data is read. The report lists missed lines and branches before the temporary copy is removed; no `.coverage` file is written. Paths after the random temporary directory correspond to `homeassistant/components/gaggimate/`.

The 95% threshold applies to the unrounded `TOTAL` (covered statements and branch exits divided by all statements and branch exits), not an average of module percentages. A lower result fails an otherwise successful run. Pytest failures retain their exit codes. Omit `--adapter-coverage` for the normal test run without measurement or threshold.

## Hardware validation

The adapter at `253bf4d` was tested in an isolated Home Assistant test instance using locally built and installed wheels for Core `2027.1.0.dev0` and `gaggimate-client` `0.1.0.dev0`. The machine was a Gaggia Classic E24 with GaggiMate Pro Rev 1.0, display and controller firmware `v1.10.0`, and a Bluetooth scale.

- **Lifecycle:** config flow, setup, all eight entity platforms, diagnostics, enabling disabled sensors, WebSocket reconnect, reload and unload.
- **Controls:** standby and brew, profile selection, temperature adjustment and restoration, manual brew start/stop, automatic shot completion and a five-second timed flush. The flush warning cleared afterward.
- **Mode changes:** the display confirmed steam (145 °C setpoint), hot water (100 °C) and return to brew (93 °C). The pump briefly ran automatically after leaving steam. These tests checked mode selection, not dispensing through the wand.
- **Measurements and events:** the scale, firmware, client and Core sensor agreed on 40.2 g after the flush. Core received `shot_finished` and `shot_saved`; the new shot appeared in the history index. Recent shots and notes were also read successfully.
- **Firmware:** the stable-channel check returned `1.10.0`. The machine can initially report an empty version; the sensor should show `unknown` until a result arrives.

Firmware installation, switching to nightly, cleaning cycles, deleting shots, warning confirmation, deliberate scale disconnection and hold-to-flush release were not verified on hardware. No grinder, wired scale or dual-boiler hardware was tested.

## Local setup

The snapshot is based on Home Assistant Core commit `a92a7a3f08653b1262b854cb13d3a587447e3408`. From the repository root of a clean Core checkout at that revision, check and apply `core-registration.patch` with `git apply --check` and `git apply`, then copy the two GaggiMate directories to their matching paths. Verify that `git diff --stat` lists all six patched files and that `homeassistant/generated/integrations.json` contains `gaggimate`. Running `git apply` in a subdirectory can silently skip paths outside it. Do not apply it to the existing development checkout: it already contains these changes. Regenerate the English translation in Core with `python3 -m script.translations develop --integration gaggimate`.

Keep working and running the HA tests in the separate Core checkout. Its development environment uses the local `gaggimate-client` package; the version pinned in the prototype manifest is not published on PyPI. The copy here is for sharing and does not sync automatically. See the integration's `quality_scale.yaml` for outstanding work.
