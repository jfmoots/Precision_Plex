# Changelog

Latest published integration: **v5.5.33**, matching the manifest. For current behavior, use the [README](README.md) and [documentation index](docs/README.md). Entries below describe their release at the time; later releases supersede earlier behavior.

## Precision Plex v5.5.33 - Adaptive slide timing

Each direction uses learned timing for estimated position and intermediate moves after three consistent full runs. Configured times remain the fallback. CAN still controls full travel on the split installation. Install via Marketplace and restart HA before updating the injector to v0.6.17. Keep the v0.6.16 receiver. Supervise movement and keep factory controls available.

## v5.5.32 - CAN-guided full slide travel

Full extension and retraction on the reference split installation now release on a matching CAN drive stop. HA also watches CAN during direct Bluetooth fallback. Jog, intermediate positions and awning behavior remain separate. Stops alone do not establish endpoints.

Install via HACS, restart HA and update both ESPs to [v0.6.16](https://github.com/jfmoots/esphome_precision_plex_lin/releases/tag/v0.6.16) before operating. Review the [setup and safeguards](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.16/docs/can-full.md). Full requests can exceed configured travel times. Supervise movement and keep the factory controls available.

[Full Workbench](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.16/dashboards/lin_workbench.yaml) · [Slides view](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.16/dashboards/sofa-diagnostics-view.yaml)

## v5.5.31 - Slide travel observation

Observe sofa, wardrobe and bedroom travel independently. Track cumulative drive time across pauses, estimate position through reversals, and compare LIN release with CAN stop. Only qualifying continuous runs from an inferred opposite endpoint train the direction-specific model. Estimates and recent history survive restart with reduced confidence.

Install through HACS and restart Home Assistant. Pair with the [v0.6.15 combined receiver](https://github.com/jfmoots/esphome_precision_plex_lin/releases/tag/v0.6.15) and update the [Precision Plex Workbench](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.15/dashboards/lin_workbench.yaml) or the [Slides view](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.15/dashboards/sofa-diagnostics-view.yaml). Existing covers, timers, padding and command injection are unchanged. Without CAN telemetry the new sensors wait for data. Inferred positions are estimates.

## v5.5.30 - Persistent slide positions and adjustable endpoint padding

Bedroom, wardrobe and sofa slides retain fractional position estimates across restarts and integration reloads. Each slide has separate open and close padding controls (0 to 5 seconds in half-second steps). Padding defaults to zero. No bridge update is required.

The existing Open Seconds and Close Seconds settings represent typical travel time. If a setting already includes extra hold time, subtract that allowance before adding it as padding. For example, 30 seconds of travel plus 2 seconds of padding keeps a 32-second full extension. A halfway move from closed takes 15 seconds.

Padding applies only to commands targeting a fully extended or retracted slide, up to 90 seconds total. Partial moves, jogs and position estimates exclude padding. A request at an already estimated endpoint does not start another hold. Supervise all movement and observe equipment limits. Timing cannot confirm physical travel. Check the initial estimate after upgrading and use the matching reset button at a known endpoint.

## v5.5.29 - Separate LIN telemetry and command routing

Use a dedicated PMM receiver for LIN telemetry while the wireless TP bridge handles command injection, local timing and acknowledgments. LIN Workbench reports independent receiver and injector health.

Existing single-bridge installations keep their current behavior. For split operation, install the [v0.6.12 receiver](https://github.com/jfmoots/esphome_precision_plex_lin/releases/tag/v0.6.12) and configure the existing Precision Plex entry. Set the bridge ID to the receiver and the injector ID to the wireless TP node. Keep Bluetooth re-pairing off. No entity migration is required.

The integration checks both paths before dispatching native LIN commands. Loss of the injector does not invalidate fresh PMM readings. The tested v0.6.11 injector can stay installed.

## v5.5.28 - Timed slide controls

Bedroom, sofa and wardrobe covers now estimate position from elapsed command time and the existing per-direction travel settings. This removes the slide encoder requirement, calibration subscriptions and three-second no-movement check. Existing cover IDs, jog controls, HVAC features and awning current sensing are preserved.

**Supervise travel.** A command can continue for the requested time even if a slide never starts. Stop immediately if travel is abnormal. After upgrading, verify each physical endpoint and correct the displayed estimate with the matching reset button. Review automations that relied on encoder attributes.

The standard HA buttons follow estimated endpoints. Manual jog remains available. The bridge update is independent.

## v5.5.27 - Coordinated HVAC command sessions

- Publishes the local `precision_plex.set_hvac` action for combined mode, Fahrenheit setpoint, and fan requests.
- Holds one command-only Bluetooth session across all HVAC request steps and their PID37 confirmations.
- Registers confirmation listeners before writes, aborts conflicting feedback, and waits 600 ms after mode changes for remembered setpoints.
- Preserves optional bridge HVAC delegation with request correlation, bounded sequence reservation, and Pi fallback only after an explicit zero-write `not_sent` response. RC7 does not advertise the capability and continues using the Pi path.
- Passes 73 simulated integration tests, including session lifetime, coordinated settings, and bridge response handling. Compatible bridge HVAC execution, cold power-loss, and additional physical command tests remain pending.
- Includes the v5.5.26 slide feedback protection; no bridge firmware update is required.

## v5.5.26 - Slide encoder feedback recovery

- Rejects travel for calibrated slides when encoder feedback is missing, while retaining Stop.
- Preserves the last encoder position during missing feedback instead of estimating movement from elapsed command time.
- Monitors encoder availability throughout commands, including short jogs, and stops the hold stream on feedback loss.
- Documents initial encoder publication after telemetry-node restart; timing-only uncalibrated installations retain their existing behavior.
- Passes 53 integration regression tests and stationary node-reboot/HA-reconnect checks. Physical movement and cold power-loss validation remain pending.

## v5.5.25 - Georgetown HVAC controls

- Adds front and rear climate entities for the verified Georgetown GT5 34M5 profile.
- Sends setpoint, mode, and fan changes over short-lived Bluetooth sessions and confirms the result using LIN PID 0x37. Touchscreen changes also update the climate entities.
- Offers Off, Low, and High for the fan in Off mode, and Auto, Low, and High in Cool mode. Heat-source presets follow each zone's supported modes.
- Battery-only mode transitions remain unverified.

## v5.5.24 - Short-lived Bluetooth commands

- Uses a command-only BLE connection when fresh LIN feedback can confirm the result. Reuses an existing BLE session and retains subscribed Bluetooth fallback when LIN feedback is unavailable.
- Sends each command sequence on one connection and serializes access through disconnect. An uncertain toggle write is never automatically repeated.
- Keeps a movement session through release and suppresses further hold writes if Stop is requested during reconnection. LIN motion handling and release payloads are unchanged.
- Corrects the awning-light press and release labels while preserving the existing wire sequence and timing.

## v5.5.23 - LIN Feedback and Awning Close Confirmation

- Reports per-source LIN freshness, last-known feedback, and counts and timestamps of stale episodes while snapshots continue arriving.
- Counts and logs a suppressed one-sample Bluetooth state glitch when the stable frame returns, and treats the returning frame as valid.
- Leaves the smart patio awning position unknown when a retract times out without seat confirmation. Home Assistant restores this status after restart.

## v5.5.22 - Separate LIN Health Diagnostics

- Separate bridge and bus problems from stale generator feedback and unavailable output or motion commands.
- Report feedback and action problems after six continuous seconds and clear them on recovery, independently of Bluetooth reconnection.

## v5.5.21 - Signed Slide Encoder Position

- Calibrates the bedroom, sofa, and wardrobe slide positions from both signed motor counts.
- Uses each slide's confirmed retracted and extended readings to align the motors.
- Preserves legacy telemetry and calibration until both signed endpoints are recorded.

## v5.5.20 - Motion Completion and LIN Recovery

- Preserves slide calibration when a motion request fails, stops early, or reports no movement.
- Refreshes HA entities when an expired LIN link recovers with an unchanged heartbeat.
- Lets each Precision Plex entry bind to a specific ESPHome LIN bridge. Automatic binding is available for one coach and one bridge.

## v5.5.19 - LIN Generator Control and Bluetooth Failover

- Prefers LIN for generator Start, Stop, AutoStart, and AutoStop with bridge firmware v0.6.8.
- Releases Bluetooth when the complete LIN command path is healthy and reconnects on LIN loss.
- Adds a LIN Command Path Problem diagnostic and logs outage and recovery transitions.

## v5.5.18 - LIN Slide Control

- Prefers LIN for bedroom, sofa, and wardrobe slide movement when the matching bridge actions are available.
- Uses Bluetooth when LIN is unavailable before sending or the bridge confirms that it sent no command.
- Preserves existing position tracking and endpoint calibration for all three slides.

## v5.5.17 - LIN Patio Awning Control

- Prefers a compatible ESPHome bridge for patio-awning movement, including the Carefree flip.
- Renews LIN movement leases while awaiting acknowledgement and checks PID32 for stop feedback.
- Prefers acknowledged LIN commands for the awning light, water pump, and water heater.
- Uses Bluetooth when LIN is unavailable before sending or confirms that it sent no command.

## v5.5.16 - Immediate Toggle Feedback

- Publishes Home Assistant and HomeKit toggle requests immediately instead of
  waiting for the LIN bridge to echo the outgoing PID5E command.
- Matches that fast LIN echo to the already-published local request so it is
  not interpreted as a second toggle.
- Extends PID32 confirmation hold time from 12 to 45 seconds, covering observed
  cases where frequent PID32 frames retain the old output bit for more than 12
  seconds without causing an on/off UI bounce.
- Applies the same behavior to awning light, water pump, and water heater
  controls while retaining PID32 as authoritative confirmation.

## v5.5.15 - Restart-Safe LIN Synchronization

- Rejects command intents older than five seconds when the bridge supplies
  command age, preventing cached awning or slide commands from being replayed
  during initial synchronization.
- Establishes a no-replay command baseline for older bridge firmware that
  cannot report command age.
- Pairs with LIN bridge firmware v0.6.5, which periodically resends complete
  telemetry after Home Assistant restarts.

This is the current release index. Older root-level release-note files and
[archived history](docs/release_history.md) are retained for reference;
detailed descriptions also remain attached to GitHub releases.

## v5.5.14 - Automatic Slide Endpoint Learning

- Learns and persists the live Bedroom, Wardrobe, or Sofa quadrature endpoint
  when a full extend/retract command completes normally.
- Fixes completed movements snapping to 100%/0% only temporarily before the
  next quadrature update restored an intermediate percentage.
- Does not learn endpoints from jogs, partial-position moves, or stopped
  commands, and does not change Patio Awning behavior.

## v5.5.13 - Persistent Slide Quadrature Calibration

- Converts the Bedroom, Wardrobe, and Sofa Reset Fully Retracted/Extended
  buttons into persistent two-point quadrature calibration controls.
- Calculates slide position from the learned retracted and extended counts
  instead of immediately overwriting resets with fixed default travel counts.
- Adds calibration status and learned endpoint counts to slide diagnostics.
- Does not change Patio Awning behavior.

## v5.5.12 - Persistent Awning Endpoints

- Normalizes restored time estimates within 10% of either awning endpoint to
  the integration's synthetic 0% or 100% endpoint.
- Listens continuously for ESPHome awning extend and retract endpoint events,
  including wall-panel movement, and writes the confirmed endpoint to Home
  Assistant immediately.
- Holds both confirmed endpoints through trailing controller motion telemetry
  until authoritative idle is reported.

## v5.5.11 - Authoritative Carefree Flip Completion

- Keeps the synthetic 100% awning endpoint after the configured Fabric Tighten
  duration completes.
- Ignores provisional idle state while delayed PID32/02BB telemetry still
  reports retract motion.
- Releases endpoint protection only after authoritative controller telemetry
  confirms both awning directions idle.

## v5.5.10 - Stable Carefree Flip Endpoint

- Holds the smart awning's synthetic 100% endpoint through trailing Carefree
  Flip retract telemetry.
- Releases the endpoint hold only after authoritative controller-idle telemetry.
- Clears the hold normally when a genuine open, close, or jog begins.

## v5.5.9 - Stable Awning Position After Restart

- Prevents stale startup motion bits from advancing the patio awning's
  time-based position estimate after a Home Assistant restart.
- Waits for authoritative idle telemetry before accepting unsolicited awning
  motion, while keeping Home Assistant commands immediately responsive.
- Preserves the smart current-sense Carefree Flip sequence and its synthetic
  100% open endpoint.

## v5.5.8 - Recorder-Friendly Telemetry

- Accepts compact v0.6.4 firmware heartbeats while preserving the last full
  telemetry snapshot and the existing four-second bridge timeout.
- Removes raw BLE packets, decoder mappings, high-frequency awning current,
  packet counters, and snapshot counters from ordinary entity attributes.
- Retains raw forensic data and the last complete LIN snapshot in Download
  diagnostics; awning current remains available as its dedicated ESPHome
  sensor.
- Documents excluding the internal LIN snapshot event from Recorder history.
- Pairs with ESPHome Precision Plex LIN v0.6.4.

## v5.5.7 - Thread-Safe LIN Updates

- Marshaled the complete LIN coordinator update path onto Home Assistant's
  event loop when a transport listener fires from another thread.
- Kept same-loop LIN updates immediate while protecting snapshot expiry,
  per-source expiry, discovery, state-change, and snapshot listener paths.
- Captured each snapshot, command intent, and bridge identity at the listener
  boundary so queued cross-thread updates retain the event that triggered them.

## v5.5.6 - Fast PID1F/PID5E Command Intent

- Added one normalized command-intent consumer for PID1F and PID5E events.
- Made wall-panel, Wireless TP, and Home Assistant toggle/motion requests appear
  immediately while PID32 remains authoritative confirmation.
- Deduplicated request/active motion phases, repeated holds, idle frames, and
  injected PID5E echoes in the firmware/integration event contract.
- Retained local optimistic feedback only as a compatibility fallback for
  bridges older than v0.6.3.
- Paired with ESPHome Precision Plex LIN v0.6.3.

## v5.5.5 - LIN Generator Runtime and Responsive Generator Commands

- Prefers the complete validated PIDBA LIN generator runtime and retains BLE
  as a field-level fallback.
- Adds immediate Start Requested, Stop Requested, AutoStart Requested, and
  AutoStop Requested generator-status feedback while waiting for telemetry.
- Keeps Generator Running authoritative rather than optimistically changing it.
- Keeps generator command buttons available with the BLE command path instead
  of cycling availability with each status, preventing false button activity.
- Removes the unsupported fixed five-second PID32 schedule claim.
- Pairs with firmware v0.6.2 and its corrected PID32 generator-running bit.

## v5.5.4 - Command-Responsive PID32 Controls

- Added one shared provisional-state layer for every stateful Home Assistant
  control backed by the slower PID32 output bitmap.
- Made awning-light, water-pump, and water-heater controls update their control
  entities and matching binary sensors immediately.
- Made Bedroom, Wardrobe, and Sofa slide plus Patio Awning movement state react
  immediately to Home Assistant open, close, jog, and stop commands.
- Prevented stale PID32 frames from bouncing controls back to their previous
  state while the next scheduled PID32 broadcast is pending.
- Reconciled provisional values automatically when PID32 or BLE 02BB confirms
  the command, with a safe 12-second fallback when confirmation never arrives.
- Retained the independent 30-second LIN source freshness grace periods; those
  prevent unavailable flicker and are separate from command responsiveness.

## v5.5.3 - Stable LIN Telemetry and Quieter Diagnostics

- Added independent 30-second freshness grace periods for core telemetry,
  PID32 outputs, PIDEC power flags, and both PID37 HVAC zones.
- Kept the four-second whole-bridge timeout for genuine event transport loss.
- Prevented ignition, AC/converter, tank heater, HVAC, and other rotating LIN
  fields from cycling through unavailable between broadcasts.
- Disabled high-churn BLE forensic entities by default.
- Added a one-time config-entry migration that applies the quieter diagnostic
  defaults to existing installations.

## v5.5.2 - Two-Zone HVAC Freshness

- Added independent last-seen handling for alternating PID37 HVAC zones.
- Added regression coverage for zone availability and bridge-heartbeat loss.

## v5.5.1 - Change-Driven LIN Updates

- Made decoded LIN changes update Home Assistant immediately.
- Treated unchanged snapshots as freshness heartbeats without rewriting every
  Precision Plex entity.
- Added confirmation-aware feedback for awning-light, water-pump, and
  water-heater commands.

## v5.5.0 - Integration-Owned LIN Telemetry

- Added the versioned ESPHome LIN snapshot event transport.
- Moved decoded LIN entities, availability, and source selection into the Home
  Assistant integration.
- Added tank-heater, AC/converter, ignition, and two-zone HVAC telemetry.
- Retained field-level Bluetooth fallback and Bluetooth commands.

## v5.4.x - LIN-Preferred Telemetry and Motion Decodes

- Added LIN-preferred telemetry selection with Bluetooth fallback.
- Corrected Bedroom, Sofa, and Wardrobe slide movement direction decoding.
- Published LIN movement state for slides and the patio awning.
- Hardened BLE telemetry parsing while bringing the LIN transport online.

## v5.3.x - BLE Validation and Forensics

- Added conservative 02AA and 02BB packet validation.
- Added state-word and coach-voltage confirmation filters.
- Added bounded packet rejection diagnostics and comparison metadata.
- Improved reconnect behavior during long-running slide and awning commands.
- Fixed configuration-flow discovery and pairing behavior.

## v5.2.x - Quadrature Slide Telemetry

- Added optional quadrature position telemetry for Bedroom, Sofa, and Wardrobe
  slides.
- Preserved timing-based fallback when hardware telemetry is unavailable.

## v5.1.x - BLE Reliability and Optional Motion Telemetry

- Improved notification-first BLE startup and reconnect behavior.
- Added optional ESPHome motion telemetry and position-source diagnostics.

## v5.0.0 - Production Integration Baseline

- Consolidated native Home Assistant lights, switches, covers, buttons,
  numbers, binary sensors, and telemetry sensors.
- Preserved the tested Georgetown GT5 34M5 coach profile.

## Earlier milestones

- Introduced coach profiles and native cover entities.
- Added built-in BLE pairing and bonding.
- Added generator telemetry and guarded generator commands.
- Completed coach battery, tank, and propane telemetry decoding.
- Established persistent BLE communication and factory-control coexistence.
