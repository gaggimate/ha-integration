# GaggiMate local prototype

GaggiMate monitors and controls a GaggiMate-equipped espresso machine on your local network. The Core adapter was tested with a local simulator and on a Gaggia Classic E24 running firmware `v1.10.0`. The live tests covered brewing, timed flushing, mode changes, profile selection, temperature control and Bluetooth weight readings. Not all controls were tested on hardware.

## Add or remove a machine

1. Connect the machine to a network reachable from Home Assistant and confirm its web interface is accessible.
2. In your local Home Assistant development checkout, open **Settings → Devices & services → Add integration → GaggiMate**.
3. Enter the machine's IP address or resolvable hostname as **Host** and the web interface port as **Port** (default `80`). Do not enter a URL or a path.

To remove it, open its entry in **Settings → Devices & services**, open the entry menu, and choose **Delete**. This only removes it from Home Assistant; it does not change settings or delete shots on the machine.

## Upgrade an existing HACS installation

1. Make a full Home Assistant backup, including the registries. Record your machine address and any customized entity IDs. Verify the address still belongs to your machine and pause control automations.
2. Only on a Core build containing this integration and its client, remove the HACS custom integration files (`custom_components/gaggimate`) so they no longer override Core. **Do not delete the entry in Devices & services or add it again.** Restart Home Assistant.
3. Review automations that use select values: for example, `Hot Water` is now `hot_water` and the update channels are `latest` and `nightly`. Check that the existing `gaggimate` entry, device, entity IDs, names and disabled settings are intact. Check temperature before enabling controls. Capability-dependent entities can wait for telemetry. The old temperature, pressure, tank level and scale connection keys remain in use. The two old firmware availability sensors remain alongside the new binary sensors for existing automations.
4. If migration reports conflicting identifiers, do not merge entries or edit `.storage`. Check for duplicates using the same host, even on different ports. To roll back, restore the pre-upgrade backup and original integration together; the old code does not understand version 2.

## Discovery and address changes

With no existing entry, an announcement for `_gaggimate._tcp.local.` can suggest a machine. Verify the displayed IP and port before confirming. Home Assistant then checks for live temperature data. Add additional machines manually. Discovery never changes a saved endpoint.

A successful connection does **not** prove which machine is listening. Use a trusted network and a DHCP reservation or stable hostname. A reassigned IP or DNS name could redirect controls to another machine. If the machine moves, disable control automations and restore its original network mapping before use. In-place address changes are unavailable without a verifiable identifier. Removing and adding an entry is not an ID-preserving migration.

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
- The admin-only `gaggimate.trim_shot_history` action permanently deletes old shots from each loaded machine. Set `max_shots` to the number to retain. `keep_annotated` now defaults to `true`, including for existing automations that omit it. Set it to `false` only if you intend to delete annotated shots too. When enabled, annotated shots and shots with unreadable notes are protected and do not count toward the limit.

## Troubleshooting and known limitations

- If setup cannot connect, check that the web interface is reachable **from the Home Assistant host** and verify the host and port. If a `.local` hostname does not resolve there, use the IP address with a DHCP reservation.
- If pressure is absent, check whether the device supports it and whether the entity is disabled. A reading of 0 bar is not a detection failure.
- For a support report, download diagnostics from the integration menu. The report contains connection and pressure-capability flags, not addresses or raw telemetry.
- Setup checks normalized host and port and known legacy discovery names. Other aliases, including an IP address and an unrelated DNS name for the same machine, can still create duplicate entries.

## Remaining upstream work

Publish the client from a public tagged CI release after licensing is settled. Add the Core brand assets and move this documentation into the Home Assistant website repository. Validate discovery on real firmware and test the upgrade on a backed-up HACS instance. Verified identity is still required for address changes and alias detection. See `quality_scale.yaml` for the detailed checklist.
