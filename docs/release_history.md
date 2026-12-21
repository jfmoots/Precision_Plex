# Archived Release History

> This historical archive ends at v5.5.16 and contains superseded behavior. Use the [current changelog](../CHANGELOG.md) for later releases and the [documentation index](README.md) for current guides.

## v5.5.16 - Immediate Toggle Feedback

- Makes local awning-light, water-pump, and water-heater commands visible to
  Home Assistant and HomeKit before the Bluetooth write completes.
- Consumes the resulting fast LIN command echo without double-toggling state.
- Holds the requested state while PID32 packets still contain the prior output
  bit, eliminating the 12-second fallback bounce seen before confirmation.

## v5.5.14 - Automatic Slide Endpoint Learning

- Persists the observed quadrature count after successful full slide commands.
- Keeps completed full retract/extend positions at 0%/100% across subsequent
  telemetry updates and Home Assistant restarts.
- Excludes jogs, intermediate targets, interrupted commands, and the awning.

## v5.5.13 - Persistent Slide Quadrature Calibration

- Learns and restores separate retracted and extended quadrature totals for
  Bedroom, Wardrobe, and Sofa slides.
- Makes endpoint reset buttons persist the live encoder calibration rather
  than setting a position that the next telemetry update immediately replaces.
- Leaves the Patio Awning implementation unchanged.

## v5.5.12 - Persistent Awning Endpoints

- Restores near-endpoint time estimates as synthetic 0% closed or 100% open.
- Persists ESPHome current-sense endpoint events for Home Assistant and
  wall-panel movement.
- Protects both endpoints from trailing motion telemetry until confirmed idle.

## v5.5.11 - Authoritative Carefree Flip Completion

- Holds the synthetic 100% endpoint after Fabric Tighten completes.
- Uses confirmed controller motion bits—not provisional command state—to
  determine when trailing retract telemetry is truly idle.

## v5.5.10 - Stable Carefree Flip Endpoint

- Latches the current-sense 100% open endpoint through trailing Flip telemetry.
- Releases the latch after confirmed controller idle or a new movement command.

## v5.5.9 - Stable Awning Position After Restart

- Prevents stale startup motion bits from increasing the patio awning's saved
  time-based position estimate.
- Arms unsolicited wall-panel motion tracking after confirmed idle telemetry.
- Retains the current-sense Carefree Flip sequence and synthetic 100% endpoint.

## v5.5.8 - Recorder-Friendly Telemetry

- Merges compact firmware heartbeats into the last complete LIN snapshot.
- Keeps raw packets and high-churn research values out of operational entity
  attributes while retaining them in Download diagnostics.
- Documents excluding the internal snapshot event from Recorder.
- Paired with ESPHome Precision Plex LIN v0.6.4.

## v5.5.7 - Thread-Safe LIN Updates

- Runs LIN-originated coordinator mutations and entity notifications on Home
  Assistant's event loop, including timeout-driven availability changes.
- Preserves immediate processing for listeners already executing on that loop.
- Captures LIN update data before scheduling cross-thread work so command
  intent events cannot be replaced by a newer snapshot while queued.

## v5.5.6 - Fast PID1F/PID5E Command Intent

- Normalizes touchscreen and Wireless TP command traffic into immediate
  requested state for toggles and motion.
- Deduplicates motion phases, holds, releases, and injected command echoes.
- Keeps PID32/02BB authoritative and older firmware compatible.
- Paired with ESPHome Precision Plex LIN v0.6.3.

## v5.5.5 - LIN Generator Runtime and Responsive Generator Commands

- Added validated LIN-preferred generator runtime with Bluetooth fallback.
- Added immediate requested-state feedback for generator commands.
- Stabilized generator button availability to eliminate false Pressed activity.
- Paired with ESPHome Precision Plex LIN v0.6.2.

## v5.5.4 - Command-Responsive PID32 Controls

- Consolidates stateful HA controls behind one provisional PID32 state layer.
- Updates awning-light, water-pump, water-heater, awning, and all slide control
  states immediately while PID32 confirmation is pending.
- Keeps matching cover and binary-sensor states synchronized.
- Reconciles on PID32/02BB confirmation and safely falls back after 12 seconds.
- Retains the independent 30-second LIN source freshness grace periods.

## v5.5.1 - Change-Driven LIN Updates

- Treats unchanged LIN snapshots as freshness heartbeats without rewriting all
  integration entities.
- Reacts immediately when a decoded telemetry value changes.
- Added immediate requested-state feedback for awning light, water pump, and
  water heater commands.
- Holds the requested UI state while waiting for periodic PID32 confirmation.
- Clears the pending state as soon as LIN confirms it.
- Reverts to confirmed telemetry after ten seconds if the command does not
  take effect, and clears optimism immediately when a BLE write fails.

## v5.5.0 - Integration-Owned LIN Telemetry

- Added the versioned ESPHome LIN snapshot event transport.
- Moved decoded telemetry entities, availability, and freshness policy from
  the ESPHome YAML into the Precision Plex integration.
- Added tank-heater, AC/converter, ignition, and both PID37 HVAC zones as
  integration-owned LIN-only entities.
- Kept compatibility with the v0.5.x ESPHome entity transport during upgrades.
- Kept generator cumulative runtime and every command on Bluetooth.

## v5.3.7 - BLE Hardening and Packet Validation

- Added packet health diagnostics for rejected 02AA and 02BB frames.
- Added 02BB state-change confirmation to suppress one-sample switch/status ghosts.
- Added coach battery voltage range and jump confirmation for 02AA telemetry.
- Added BLE hold-stream reconnect/retry behavior for long-running cover commands.

## v5.2.0 - Quadrature Slide Telemetry

- Added Bedroom Slide quadrature telemetry support.
- Converted Sofa and Wardrobe slide telemetry from experimental pulse-counter position estimates to ESPHome `rotary_encoder` quadrature travel counts.
- Added default full-travel quadrature counts for Bedroom, Sofa, and Wardrobe slides.
- Added `quadrature_*` diagnostic cover attributes.
- Fixed startup source selection so valid quadrature telemetry is used immediately after Home Assistant restart.
- Fixed retract-direction position updates by treating quadrature travel as absolute position rather than a cumulative pulse counter.
- Preserved timing-based position fallback for all slides when telemetry is unavailable.
- Preserved automatic ESPHome entity discovery for differing Home Assistant entity names.

## v4.2.0 — Native Cover Entities

## v5.1.3 - Notification-First BLE Startup Recovery

- Changed BLE startup to subscribe directly to 02BB and 02AA notifications.
- Removed startup dependency on the old session-prime write and initial GATT reads.
- Fixes GATT `Unlikely Error` / `TimeoutError` loops seen after fresh HAOS restore and BLE re-pair.
- Preserves all existing decoded telemetry and controls.


- Promoted the awning and slide controls as the primary native Home Assistant cover interface.
- Kept existing cover unique IDs and legacy jog/calibration controls for compatibility.
- Added the awning device class to improve UI/HomeKit presentation.
- Added explicit diagnostic attributes identifying native cover entities and preserved legacy support.

# Release History

## v4.1.0 — Coach Profile Foundation

- Added the first coach profile architecture.
- Moved Georgetown GT5 34M5 state-bit and command mappings into `custom_components/precision_plex/profiles/georgetown_gt5_34m5.py`.
- Kept the Georgetown GT5 34M5 profile as the default active profile to preserve v4.0.3 behavior.
- Added active profile information to diagnostics.


## v4.0.3 — Cleanup & Diagnostics

- Added Home Assistant diagnostics support for redacted config, BLE connection details, raw 02BB/02AA frames, decoded state bits, tank/LP percentages, coach voltage, and generator status/runtime.
- Updated package version and README references to v4.0.3.
- Removed generated Python cache files from the GitHub-ready ZIP.

## v2.6.33 - Feature Complete Release with Official App Protocol Documentation

- Promotes v2.6.32 into an expanded GitHub-ready release.
- Adds official Precision Plex app diagnostic details to the documentation.
- Documents the tested coach profile: `Model_Georgetown_GT_34M5_w_2AC`.
- Documents app/version details: App Version `5.06.01`, File Version `3.989`, STM Version `4`.
- Documents official app BLE characteristic names: `ANDROID1_CHAR_UUID`, `ANDROID2_CHAR_UUID`, `ANDROID3_CHAR_UUID`, and `BLE_TX_CHAR_UUID`.
- Documents the official app pairing/bond-verification sequence.
- Documents that HVAC is disabled in the official app for this coach profile with `hvacSupportOnApp false` and `hvacSendsHeatPumpBits false`.
- Clarifies implemented app-visible features and features not present in the official app on the tested coach.

## v2.6.33 - GitHub Ready App-Visible Feature Complete Release

- Promoted validated v2.6.31 generator work into a GitHub-ready release.
- Updated README and docs to reflect that the tested coach's core app-visible Precision Plex feature set is complete.
- Expanded protocol documentation for Level Monitor, LP, generator runtime, generator status, AutoStart, AutoStop, and Will Not Start.
- Removed unavailable app features from the future-work target list for the tested coach.

## v2.6.31 - Generator Will Not Start Status Test

- Added Generator Status decoding for failed AutoStart state.
- Maps 0x2004 / status byte 0x20 to `Will Not Start`.
- Preserves v2.6.30 Generator AutoStart / AutoStop buttons and interlocks.
- Unknown future generator status codes are exposed as unknown states and logged with raw 0x002B payloads.

## v2.6.30 - Generator AutoStart / AutoStop Test

- Added Generator AutoStart button.
- Added Generator AutoStop button.
- Added Generator Status sensor.
- Added status-aware safety interlocks for all generator command buttons.
- Decoded managed generator transition values observed in 0x002B / 02AA telemetry.

## v2.6.29 - Generator Control & Complete Coach Monitoring

- Current GitHub-ready release.
- Consolidates tested work from v2.6.3 through v2.6.28.
- Adds confirmed Generator Start and Generator Stop buttons.
- Adds generator command safety interlocks using live generator running telemetry.
- Confirms generator running status and runtime hours from the `0x002B` / `02AA` status packet.
- Confirms runtime updates live with the Precision Plex display.
- Keeps Fresh, Grey, Black, LP Gas, Coach Battery, water pump, water heater, awning, and slide functionality unchanged.

## v2.6.28 - Generator Control Test

- Added guarded Generator Start and Generator Stop buttons.
- Added safety interlocks using live generator running telemetry.
- Start is blocked while running.
- Stop is blocked while stopped.
- Both commands are blocked if generator state is unknown.

## v2.6.27 - Generator Telemetry Test

- Adds Generator Running binary sensor from the confirmed `0x002B` / `02AA` status packet.
- Adds Generator Runtime sensor decoded from bytes 7-8 as big-endian tenths of hours.
- Confirmed example: `0x04B4` = 120.4 hours.
- Keeps the existing Fresh, Grey, Black, LP Gas, and Coach Battery decoders unchanged.

## v2.6.26 - Level Monitor Complete / GitHub Ready

- Cleaned and consolidated the tested releases from v2.6.3 through v2.6.25.
- Includes confirmed Level Monitor telemetry:
  - Coach Battery
  - Fresh Water Tank
  - Grey Water Tank
  - Black Water Tank
  - LP Gas Tank
- Documents the confirmed `02AA` / handle `0x002B` nibble model.
- Keeps the tested control stack for awning light, water pump, water heater, awning, bed slide, wardrobe slide, and sofa slide.

## v2.6.25 - LP Gas Level Test

- Added LP Gas Tank sensor from the confirmed `0x002B` / `02AA` levels packet.
- LP Gas mapping: `0=0%`, `2=25%`, `5=50%`, `7=75%`, `A=100%`.

## v2.6.24 - Tank Model Complete Test

- Added Black Water Tank sensor from the `0x002B` / `02AA` levels packet.
- Completed Fresh/Grey/Black tank nibble model.

## v2.6.23 - Fresh Nibble + Grey Tank Test

- Corrected Fresh Water to low-nibble decoding.
- Added Grey Water Tank sensor.

## v2.6.22 - Fresh Tank 02AA Decoder Test

- Added Fresh Water Tank sensor decoded from `02AA` / handle `0x002B`.
- Confirmed Fresh mapping: `0=0%`, `3=33%`, `6=67%`, `A=100%`.
- Retained coach battery voltage decoder.

## v2.6.3 - Stable Control Baseline

- Stable persistent BLE coordinator baseline.
- Clean disable / enable lifecycle.
- Working awning light, water pump, water heater, awning, bed slide, wardrobe slide, sofa slide, binary sensors, and travel-time settings.

## v2.4.2

- Documentation and protocol reference expansion.
- Added structured documentation under `/docs`, HACS metadata, repository URLs, and Georgetown GT5 34M5 reference platform notes.

## v2.4.1

- Wireless TP replacement baseline.
- Major shift to persistent BLE connection, bidirectional synchronization, covers, position estimation, wall-panel tracking, and configurable travel times.

## v1.7.1

- Stable BLE baseline using short-lived BLE sessions.
- Final strong version of the original coexistence approach.

## v1.7.0

- Added water pump support.

## v1.5.0

- Added early wall-switch synchronization support.

## v1.0.0

- Initial working awning light control.

## v3.0.0 - Built-In BLE Pairing / Bonding

- Added config-flow BLE pairing support using a temporary BlueZ `NoInputNoOutput` pairing agent.
- Promoted the successful Precision Plex pairing workflow validated against the `Precision - D244B4` BLE endpoint.
- Confirmed pairing occurs through standard BLE SMP bonding/security, followed by the existing app/session initialization payload.



## v4.2.1

- Added clean native cover entities alongside the original preserved cover entities.
- Intended for cleaner Home Assistant and HomeKit naming without breaking existing dashboards or automations.

## v5.1.5 – Wardrobe Slide Pulse Telemetry Support

- Added optional Wardrobe Slide ESPHome pulse telemetry support.
- Added Wardrobe Slide pulse travel/sync diagnostics and endpoint snapping.
- Preserved time-based fallback when telemetry is unavailable.

## v5.3.8 — BLE Packet Forensics

Adds deeper BLE rejected-packet diagnostics including last rejected packet hex, packet length, packet type, rejection percentage, reason counts, packet length counts, packet type counts, and a Reset BLE Diagnostics button.


## v5.3.10

BLE variant diagnostics for rejected 02AA packet forensics. Adds variant classification, changed-byte value summaries, and fixes 02AA seconds-since-last-good timing while keeping all forensic buffers bounded.
