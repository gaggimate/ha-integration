# Acceptance Test Plan: v0.1.0-rc1 and v0.1.0-rc2

**Scope**
- **RC1** (`141d7ee`): everything since v0.0.9: hardened protocol handling, capability-gated entity setup, new sensors/binary sensors/buttons/switches/numbers, brew confirmation, grind, cleaning, events, shot index trim repair, internal refactors.
- **RC2** (`2746ed9`): RC1 plus firmware updates (Update entities, Check for Updates button, Update Channel select).

**How to use:** run RC1 first (sections A-L), then install RC2 and run section M plus the regression pass (section N). Tick each step; a use case is *approved* only when every step in it meets its expected result. Record failures in the Results table at the end.

**Legend:** 🔒 = actuates hardware or is hard to undo, read the warning first. `[RC1]` / `[RC2]` = first release containing the feature.

---

## 0. Test environment

| Item | Needed |
|---|---|
| Home Assistant | Real instance (not the unit-test harness), Developer Tools access, log level `debug` for `custom_components.gaggimate` |
| Machine | Real GaggiMate, ideally dual-boiler with BLE scale and ToF tank sensor. If only a single-boiler is available, mark dual-boiler cases N/A and repeat on the other model later |
| Second client | GaggiMate web UI open in a browser (to test races and cross-client state) |
| Basket | Blind basket available (backflush), water in tank |
| Firmware | Note display + controller version: \_\_\_\_\_\_ / \_\_\_\_\_\_ |
| Install source | HACS custom repo, tag `v0.1.0-rc1` (then `v0.1.0-rc2` as an upgrade) |

**Automated gate (before any manual test):** run `scripts\run_tests.ps1` on the tagged commit.
- [ ] All tests pass (≈60 s), including `test_documented_entities` (README matches entities).

---

## A. Install and setup

### A1. Fresh install \[RC1]
Pre: no GaggiMate config entry.
1. Install RC1 via HACS, restart HA.
2. Settings → Devices & Services → Add Integration → GaggiMate, enter host and port 80.
3. Submit.
- **Approve if:** entry created without errors; device appears; log has no tracebacks.
- [x] Pass

### A2. Auto-discovery (zeroconf) \[RC1]
1. Remove the entry. Wait for the machine to be discovered (`_gaggimate._tcp`).
2. Open the discovered card and confirm.
- **Approve if:** discovery card shows the machine name/host; confirming creates the entry. Check the text in **English and Danish** (profile language) since `da.json`/`en.json` changed: no missing keys, no raw `{placeholder}` text.

- [x] Pass (EN)  \[ ] Pass (DA)

### A3. Bad host / unreachable \[RC1]
1. Add the integration with a wrong IP.
- **Approve if:** a clear "cannot connect" error; no entry created; form stays usable.
- [x] Pass

### A4. Upgrade from v0.0.9 \[RC1]
Pre: working v0.0.9 install with automations that use existing entities (Mode, Start Brew, Profile, temperature).
1. Update to RC1, restart HA.
- **Approve if:** existing entity IDs and automations still work; no duplicate or orphaned entities; new entities appear within a few seconds to a minute after start.
- [x] Pass

---

## B. Capability-gated entities and availability \[RC1]

### B1. Entities match the machine
1. Open the device page and compare against README → *Supported Entities* "Shown when".
- **Approve if (dual boiler):** Steam Temperature, Target Steam Temperature, Steam Heater, Steam Boiler Low present; Mode offers only Standby/Brew/Grind. **(single boiler):** none of those; Mode offers all five.
- **Approve if:** hardware-scale only entities (Tare Scale) exist only when `hs`; Tank Level Low only with a tank sensor.
- [ ] Pass

### B2. Entities created late, never removed
1. Restart HA.
2. Immediately open the device page, then again after \~1 min.
- **Approve if:** capability-gated entities may be briefly unavailable after start, then become available; none disappear.
- [ ] Pass

### B3. Connection loss and recovery
1. Power off or unplug the machine for >1 min.
2. Power it back on.
- **Approve if:** all entities go unavailable within the watchdog window (not stuck on stale values); on return, the integration reconnects by itself and values update; Brew Confirmation Pending is off.
- [x] Pass

### B4. Disabled-by-default entities
1. Check that Puck Resistance, Target Flow, Controller Link RSSI/Latency/Retransmits, Start Backflush, Start Descaling are disabled by default.
2. Enable one (e.g. Target Flow) and confirm it gets data.
- **Approve if:** matches README "Enabled by default" column.
- [x] Pass

---

## C. Monitoring sensors \[RC1]

### C1. Idle values
- **Approve if:** Current/Target Temperature, Pressure, Mode, Status = Idle, Selected Profile, Tank level, Hardware Model, firmware versions, System State = ready, Controller Link (ble/uart) all show plausible values compared with the machine display.
- [ ] Pass

### C2. During a brew
1. Start a brew (button or machine).
- **Approve if:** Status = Brewing; Process Phase changes; Heater Power, Pump Power, Pump Flow, Puck Flow, Water Pumped, Shot Volume Progress move; Current Weight follows the scale and its `source` attribute is correct (hardware / bluetooth / estimation).
1. After the brew: Water Pumped keeps its last value; Status returns to Idle.
- [ ] Pass

### C3. Scale
1. Connect, then disconnect the BLE scale.
- **Approve if:** Scale Connection, Scale Battery, Active Scale Source follow; Scale Not Connected warning follows; **Machine Events** fires `scale_disconnected` with `name` and `address`.
- [x] Pass

### C4. Tank and water level
1. Lower the tank / lift the tank switch so the level is low.
- **Approve if:** Tank level % drops; Tank Level Low turns on; Water Tank Low (ToF only) turns Active below 20 %; Steam Boiler Low reacts on dual boiler. See README note on the difference between these entities.
- [x] Pass

### C5. Warnings and diagnostics
- **Approve if:** Temperature Not Stable, Steam Switch Left On, Flush Recommended warnings turn Active/Inactive with the machine and carry a `severity` attribute. System State and Controller Error are consistent (error/mismatch → Controller Error on).
- [x] Pass

---

## D. Machine control \[RC1 hardened, existing features]

### D1. Mode and profile
1. Change Mode via the select; change Profile.
- **Approve if:** machine changes within seconds; the select and Selected Profile reflect the machine; changing from the web UI updates HA. Dual boiler never offers Steam/Hot Water.
- [x] Pass

### D2. Machine Active switch
1. Switch on, then off.
- **Approve if:** on = Brew mode, off = Standby. While the machine is not ready, both raise an error (no silent failure).
- [x] Pass

### D3. Start / Stop Brew, Flush, Clear Process 🔒
1. Start Brew, then Stop Brew. Flush, then Flush Stop (during a hold-to-flush). Clear Process after a finished process.
- **Approve if:** each does what it says; Flush Stop has no effect on a fixed-length flush and raises no error.
- [ ] Pass

### D4. Tare Scale (hardware scale only)
1. Put a weight on the scale, press Tare Scale.
- **Approve if:** Current Weight goes to 0. With only a BLE scale the button does not exist.
- [ ] Pass / \[ ] N/A

### D5. Steam Heater switch (dual boiler)
1. In Brew mode: turn on, then off.
2. In Standby: turn on while off.
3. Turn on while already on.
- **Approve if:** (1) follows state; (2) refused with an error; (3) silent no-op, no toggle back.
- [ ] Pass / \[ ] N/A

---

## E. Brew confirmation \[RC1]

Pre: set a warning severity to *Error* on the machine (e.g. empty tank or scale not connected).
1. Press Start Brew in Brew mode.
2. Observe Brew Confirmation Pending and its `warnings` attribute.
3. Press **Cancel Brew Confirmation**. Repeat steps 1-2, then press **Confirm Brew**.
4. With nothing pending, check that Confirm Brew and Cancel are unavailable.
5. With pending on, change Mode away from Brew; disconnect the machine.
- **Approve if:** Start Brew alone never brews while the warning is active; pending turns on with the right warning keys; Cancel clears it without brewing; Confirm Brew brews; buttons unavailable when nothing pending; pending clears on mode change and on connection loss; pending is cleared if cancelled from the web UI.
- [ ] Pass
1. Import the README automation "confirm only when scale warnings": trigger with a scale warning and with a tank warning.
- **Approve if:** auto-confirms only for the scale warning.
- [ ] Pass

---

## F. Grind 🔒 \[RC1]

Pre: grinder safe to run (hopper empty or portafilter/cup in place). Machine ready, not brewing.

### F1. Grind switch
1. Turn Grind on, then off.
- **Approve if:** grinder runs/stops; the switch tracks the real grinder state; also when started from the display.
1. Turn on while a brew runs.
- **Approve if:** refused with an error; the brew is not disturbed.
1. Turn Grind off while a brew runs (and no grind).
- **Approve if:** silent no-op, brew not stopped.
- [ ] Pass

### F2. Grind By Weight switch
Pre: `bta` = 1 (volumetric source).
1. Toggle on/off; compare with the web UI grind setting.
2. With no scale available, check the switch state.
- **Approve if:** follows the shared setting; shows off when no scale is available even if the stored setting is by weight.
- [ ] Pass / \[ ] N/A

### F3. Grind Target numbers
1. By time: set Grind Target Duration 10 → 25 → 10 s.
2. By weight: set Grind Target Weight 18 → 20.5 → 18 g.
3. Set the same value as current; set an off-grid value (e.g. 18.3).
4. Change the target in the web UI while HA is stepping.
5. Check availability when the target type does not match.
- **Approve if:** values reach the machine and HA shows them within a few seconds; same value sends nothing; off-grid rounds to the nearest 0.5 g; Duration is unavailable in weight mode and Weight in time mode; a race with the web UI ends in an error, never a wrong silent value.
- [ ] Pass

---

## G. Cleaning 🔒 \[RC1]

### G1. Mark Done buttons
1. Note Backflush Due / Descaling Due state. Press Mark Backflush Done, then Mark Descaling Done.
- **Approve if:** warnings reset to Inactive; no cycle runs.
- [ ] Pass

### G2. Start Backflush 🔒
Pre: blind basket in, enable the Start Backflush button.
1. Press Start Backflush.
- **Approve if:** machine goes to brew mode, selects the backflush profile and starts; pump runs. Selected Profile stays on the cleaning profile afterwards (documented). Fails with an error when not ready or while brewing. An error-level warning gives Brew Confirmation Pending instead.
- [ ] Pass

### G3. Start Descaling
- Only verify the *start/refuse paths* (not ready, brewing, confirmation) unless you intend to descale. Do **not** run it without descaler in the tank.
- [ ] Pass / \[ ] Skipped

---

## H. Events \[RC1]

1. Run a brew to completion.
2. Trigger a shot save (finish a shot that is saved).
3. Run the README "Shot finished" and "Shot saved" automations.
4. Trigger an autotune if safe, or skip.
5. Restart HA.
- **Approve if:** Shot Events shows `shot_finished` (max pressure, avg flow) and `shot_saved` (`shot_id`); automations fire once per event; after HA restart or reconnect the restored event does **not** re-notify (first condition in the example); missing attribute values show `null`.
- [ ] Pass

---

## I. Trim shot history \[RC1]

Pre: at least 8 stored shots, some annotated (note/rating/bean). Use a test machine or back up first. 🔒 This deletes shots.
1. Run `gaggimate.trim_shot_history` with `max_shots: 5`, `keep_annotated: false`.
2. Repeat with `keep_annotated: true`.
3. Run the service with the machine unreachable.
- **Approve if:** (1) only the 5 newest remain; (2) annotated shots are kept and do not count toward 5; (3) clear error, nothing deleted. On firmware without the binary index (404), the websocket fallback works.
- [ ] Pass

---

## J. Robustness \[RC1]

### J1. Concurrent control from HA and web UI
1. Change mode/profile in both clients alternately and quickly.
- **Approve if:** HA never ends up in a stale state; no tracebacks.
- [ ] Pass

### J2. Malformed or unexpected data
- Covered by automated tests (`test_protocol_hardening`, `test_handle_message`). Manually: leave the integration running for 24 h and check the log for warnings/errors.
- **Approve if:** no repeating errors; no memory growth; no reconnect storms.
- [ ] Pass

### J3. Reload and remove
1. Reload the config entry; then remove it and re-add it.
- **Approve if:** no leftover entities or tasks; reload works while the machine is offline (entry goes to retry, then recovers).
- [ ] Pass

---

## K. Documentation \[RC1]

- [ ] README entity tables match what appears on the device (spot check 10 entities).
- [ ] README links and Table of Contents work.
- [ ] `info.md` and `hacs.json` display correctly in HACS.
- [ ] Pre-release shows as *pre-release* on GitHub for both tags (commit `141d7ee`).

---

## L. RC1 exit check
- [ ] All A-K approved, or each failure triaged (blocker / known issue)
- [ ] No tracebacks in the HA log from `custom_components.gaggimate` after 24 h

---

# RC2: Firmware updates

## M. Updates \[RC2]

### M1. Upgrade RC1 → RC2
1. Update the integration to RC2, restart HA.
- **Approve if:** no re-setup; no duplicate entities; new entities appear: Display Firmware Update, Controller Firmware Update, Display and Controller Firmware Update, Check for Updates button, Update Channel select.
- [ ] Pass

### M2. Update entities show state
- **Approve if:** installed version matches Display/Controller Firmware Version sensors; "update available" matches Display/Controller Update Available and the Update Available binary sensor; latest version matches Latest Software Version.
- [ ] Pass

### M3. Check for Updates
1. Press Check for Updates (machine idle).
2. Press it during a brew.
- **Approve if:** (1) result arrives a bit later and entities refresh; (2) firmware skips the check, no crash. Button unavailable while an update runs.
- [ ] Pass

### M4. Update Channel select
1. Read the channel; select Nightly, then back to Stable.
- **Approve if:** select changes only after the machine confirms; matches the web UI; unavailable while an update runs.
- [ ] Pass

### M5. Install update 🔒 (not cancellable, reboots display)
Pre: machine idle, a newer version available (use Nightly if needed), no brew, you can power-cycle it if it fails.
1. Press Install on **Controller Firmware Update**. Watch progress.
2. After finish, install **Display** firmware.
3. Install **Display and Controller** when both are outdated.
- **Approve if:** progress % shows only for the part being flashed, all three entities show in progress during any update; the connection drops when the display reboots (entities unavailable), then the integration reconnects by itself; versions update afterwards; Display and Controller flashes controller first, then display; with nothing to update, install does nothing.
- [ ] Pass (controller) \[ ] Pass (display) \[ ] Pass (both) \[ ] Skipped

### M6. Update started from the web UI
1. Start an update from the web UI.
- **Approve if:** all three HA update entities show in progress; after it finishes they return to normal.
- [ ] Pass

### M7. Nightly warning
- **Approve if:** README warning is accurate: installing on Nightly gives no confirmation prompt in HA.
- [ ] Pass

---

## N. RC2 regression pass

Repeat quickly on RC2: A1 or A4, B3, C2, D1, E (steps 1-3), F1, H. Then:
- [ ] Automated suite passes on `2746ed9`
- [ ] No new tracebacks in HA log over 24 h
- [ ] Translations OK in EN and DA for the new Update entities and button/select names (`da.json`/`en.json` currently carry uncommitted edits: confirm they are committed before tagging the final release)

---

## Results

| ID | RC | Result (P/F/N/A) | Notes / issue link |
|---|---|---|---|
| | | | |

**Release decision:** Approved for v0.1.0 when sections L and N are fully ticked and there are no open blockers.
Signed off by: \_\_\_\_\_\_\_\_\_\_\_\_  Date: \_\_\_\_\_\_\_\_\_\_\_\_
