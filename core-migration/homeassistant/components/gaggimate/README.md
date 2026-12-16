# GaggiMate local prototype

GaggiMate monitors and controls a GaggiMate-equipped espresso machine on your local network. The Core adapter was tested with a local simulator and on a Gaggia Classic E24 running firmware `v1.10.0`. The live tests covered brewing, timed flushing, mode changes, profile selection, temperature control and Bluetooth weight readings. Not all controls were tested on hardware.

## Add or remove a machine

1. Connect the machine to a network reachable from Home Assistant and confirm its web interface is accessible.
2. In your local Home Assistant development checkout, open **Settings → Devices & services → Add integration → GaggiMate**.
3. Enter the machine's IP address or resolvable hostname as **Host** and the web interface port as **Port** (default `80`). Do not enter a URL or a path.

To remove it, open its entry in **Settings → Devices & services**, open the entry menu, and choose **Delete**. This only removes it from Home Assistant; it does not change settings or delete shots on the machine.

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
- The admin-only `gaggimate.trim_shot_history` action permanently deletes old shots from each loaded machine. Set `max_shots` to the number to retain. With `keep_annotated` enabled, annotated shots and shots with unreadable notes are protected and do not count toward the limit.

## Troubleshooting and known limitations

- If setup cannot connect, check that the web interface is reachable **from the Home Assistant host** and verify the host and port. If a `.local` hostname does not resolve there, use the IP address with a DHCP reservation.
- If pressure is absent, check whether the device supports it and whether the entity is disabled. A reading of 0 bar is not a detection failure.
- For a support report, download diagnostics from the integration menu. The report contains connection and pressure-capability flags, not addresses or raw telemetry.
- Discovery and safe address changes are not yet implemented. Configuring the same machine under different addresses can create duplicate entries. This prototype does not migrate an existing HACS entry or its entity IDs.

## Remaining upstream work

Publish the client from a public tagged CI release after licensing is settled. Add the Core brand assets and move this documentation into the Home Assistant website repository. Once stable machine identity is available, use it across setup, discovery and reconfiguration. Validate identity mismatches, address changes and duplicate detection, and plan preservation of entity IDs for any supported transition from HACS. See `quality_scale.yaml` for the detailed checklist.
