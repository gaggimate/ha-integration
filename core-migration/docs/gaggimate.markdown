---
title: GaggiMate
description: Monitor and control a GaggiMate-equipped espresso machine over your local network.
ha_domain: gaggimate
ha_config_flow: true
ha_iot_class: Local Push
ha_integration_type: device
ha_codeowners:
  - '@gaggimate'
ha_platforms:
  - binary_sensor
  - button
  - event
  - number
  - select
  - sensor
  - switch
  - update
---

The **GaggiMate** integration lets you monitor your espresso machine as it warms up, select a brew profile, and track shots in Home Assistant. You can also get reminders to refill the tank or clean the machine.

## Supported devices and prerequisites

You need an espresso machine fitted with GaggiMate. One tested setup is a Gaggia Classic E24 with GaggiMate Pro Rev 1.0 and a Bluetooth scale. Available features depend on the controller, firmware, and accessories.

- For **new entries**, including discovered machines, the display firmware must return a persistent installation ID (UUID) in response to `req:identity`. Home Assistant also checks for live temperature readings.
- Make sure Home Assistant can reach the machine's web interface. Use a trusted local network. The local API requires no credentials, and the UUID does not authenticate the machine.

{% include integrations/config_flow.md %}

If Home Assistant discovers your machine, check the address before confirming. Otherwise, enter the following details for each machine:

{% configuration_basic %}
Host:
  description: The machine's IP address or resolvable hostname, for example `192.168.1.42` or `gaggimate.local`. Omit the URL scheme, port, and path.
Port:
  description: The port of the machine's web interface. The default is `80`.
{% endconfiguration_basic %}

### Upgrading an existing entry

Existing HACS and early prototype entries without a UUID continue to work with older firmware that ignores the identity request. **Keep the existing entry.** If you delete it, you need compatible firmware to add it again.

Before upgrading the firmware, pause control automations and verify that the saved address still points to your machine. Reserve the address in your router. Home Assistant saves the first UUID it verifies at that address and checks it on every subsequent connection.

### Changing the host or port

For a verified entry, go to **Settings > Devices & services > GaggiMate**, open the entry's three-dot menu, and select **Reconfigure**. Enter the new host and port. Home Assistant rejects a different UUID. It can also update the address automatically when the discovered and live IDs both match the saved UUID.

## Supported functions

- **Monitor the machine:** View current and target temperatures, mode, process phase, tank level, maintenance warnings, and controller errors. Depending on your hardware, you can also track pressure, flow, shot weight, and scale battery level.
- **Prepare a drink:** Select a mode and profile, set the target temperature, switch to standby, or start and stop a brew. Compatible machines also offer grinder controls, grind targets by time or weight, and a separate steam heater.
- **Clean the machine:** Flush, start a backflush or descaling cycle, or mark maintenance as complete. The backflush and descaling start buttons are disabled by default.
- **Follow events:** The **Shot events** entity reports finished and saved shots. **Machine events** reports Bluetooth scale disconnections and autotune results or failures.
- **Update firmware:** Check for and install display and controller updates from the selected stable or nightly channel.

{% warning %}
Stay with the machine when operating it. **Start brew** respects warnings. **Confirm brew** overrides pending warnings. Check the machine before confirming, or select **Cancel brew confirmation**.
{% endwarning %}

## Data updates

GaggiMate pushes measurements and events over a local WebSocket connection. Home Assistant does not poll for measurements. If the stream fails, sensors become unavailable until valid readings resume.

## Examples

### Get a low-water reminder

In **Settings > Automations & scenes**, create an automation with a **State** trigger. Select the machine's **Tank level low** binary sensor and set **To** to **On**. Add the **Persistent notification: Create** action with the message `Refill the espresso machine before the next shot.`

### Compare pressure and weight during a shot

On the device page, enable **Pressure** if your machine supports it. Add **Pressure** and **Current weight** to a history graph card. After brewing, compare when pressure rose with when the cup started filling. Check **Active scale source** to see whether the weight was measured or estimated.

## Actions

### Action: Trim shot history

The `gaggimate.trim_shot_history` action permanently deletes older shots from **every loaded GaggiMate machine**. Only administrators can run it. You cannot target a single machine or undo deletions.

| Data attribute | Required | Description |
| --- | --- | --- |
| `max_shots` | Yes | Number of newest shots to keep per machine. Enter a positive integer. The UI offers 1 to 1000. |
| `keep_annotated` | No | Defaults to `true`. Protects annotated shots and shots with unreadable notes. Protected shots do not count toward the limit. Set to `false` to include them in the limit and allow their deletion. |

For example, keep the newest 50 unannotated shots on each machine, plus all protected shots:

```yaml
action: gaggimate.trim_shot_history
data:
  max_shots: 50
  keep_annotated: true
```

Avoid editing notes while trimming. The firmware cannot check notes and delete a shot in a single operation. If the connection drops, trimming stops for that machine. Shots already deleted remain deleted.

## Known limitations

- **Tare wired scale** only works with a built-in wired scale, not a Bluetooth scale.
- **Flush stop** releases a hold-to-flush operation. It does not shorten a timed flush.
- Firmware updates install the version offered by the selected channel. You cannot select an arbitrary version or back up firmware through the integration.

## Troubleshooting

### Setup fails or the machine is unavailable

Check that the web interface is reachable from the Home Assistant host using the configured port. If a `.local` name does not resolve, try the IP address. If the web interface works but setup fails, check that the display reports live temperature and supports `req:identity`.

### Home Assistant reports an identity problem

Open the repair notification under **Settings > System > Repairs**. If the saved UUID is missing from the response or has changed, Home Assistant blocks the connection. Check the address and use **Reconfigure** to point the entry back to the original machine. After a firmware downgrade, restore firmware that reports the original UUID. Add a replacement installation as a new device.

If the display cannot provide an ID, check its firmware and retry. If another entry already uses that ID, check whether two addresses point to the same machine. Home Assistant clears the identity repair notification after successful verification.

### An existing entry fails to migrate

Check for duplicate entries using the same host, even on different ports. Do not edit Home Assistant's internal storage or merge entries manually. If necessary, restore the pre-upgrade backup and the original integration together.

### Pressure is missing

The pressure sensor is disabled by default because it updates frequently. If it is not listed, check that the machine reports pressure support. A reading of 0 bar is valid.

### Trimming reports unreadable notes

Some firmware cannot distinguish missing notes from a read failure. With protection enabled, Home Assistant keeps those shots and reports incomplete trimming. Check the logs and inspect the shots in the machine's web interface before retrying. Do not disable protection just to clear the error.

If you need help, download diagnostics from the integration entry's menu.

## Removing the integration

{% include integrations/remove_device_service.md %}

Removing the entry does not change machine settings or delete shots stored on the machine.
