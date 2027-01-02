# Precision Plex Home Assistant Integration

Local monitoring and control for supported Precision Circuits Precision Plex
systems.

## Current release

**Precision Plex v5.5.33 - Adaptive slide timing**

Each direction uses learned timing for estimated position and intermediate moves after three consistent full runs. Configured times remain the fallback. CAN still controls full travel on the split installation. Install via Marketplace and restart HA before updating the injector to v0.6.17. Keep the v0.6.17 receiver. Supervise movement and keep factory controls available.

[Full Workbench](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.17/dashboards/lin_workbench.yaml) · [Slides view](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.17/dashboards/sofa-diagnostics-view.yaml)

### Persistent slide positions and adjustable endpoint padding

Bedroom, wardrobe and sofa slides retain fractional position estimates across restarts and integration reloads. Each slide has separate open and close padding controls (0 to 5 seconds in half-second steps). Padding defaults to zero. No bridge update is required.

The existing Open Seconds and Close Seconds settings represent typical travel time. If a setting already includes extra hold time, subtract that allowance before adding it as padding. For example, 30 seconds of travel plus 2 seconds of padding keeps a 32-second full extension. With configured timing, a halfway move from closed takes 15 seconds.

In timed mode, padding applies only to commands targeting a fully extended or retracted slide, up to 90 seconds total. Partial moves, jogs and position estimates exclude padding. A request at an already estimated endpoint does not start another hold. Supervise all movement and observe equipment limits. Timing cannot confirm physical travel. Check the initial estimate after upgrading and use the matching reset button at a known endpoint.

### Separate LIN telemetry and command routing

Use a dedicated PMM receiver for LIN telemetry while the wireless TP bridge handles command injection, local timing and acknowledgments. LIN Workbench reports independent receiver and injector health. See [split setup](#separate-lin-receiver-and-injector).

### Timed slide controls

Bedroom, sofa and wardrobe covers now estimate position from elapsed command time and the existing per-direction travel settings. This removes the slide encoder requirement, calibration subscriptions and three-second no-movement check. Existing cover IDs, jog controls, HVAC features and awning current sensing are preserved.

**Supervise travel.** A command can continue for the requested time even if a slide never starts. Stop immediately if travel is abnormal. After upgrading, verify each physical endpoint and correct the displayed estimate with the matching reset button. Review automations that relied on encoder attributes.

The standard HA buttons follow estimated endpoints. Manual jog remains available. The bridge update is independent.

See the [documentation index](docs/README.md) for setup, transport, HVAC, hardware, calibration, and protocol references. The [changelog](CHANGELOG.md) records released changes; supporting guides describe the current code.

## Supported systems

- Coach battery voltage
- Fresh, grey, black, and propane tank levels
- Generator status, runtime, start, stop, AutoStart, and AutoStop
- Awning light, water pump, and water heater
- Patio awning and Bedroom, Sofa, and Wardrobe slides
- Tank heater, AC/converter, and ignition telemetry from LIN
- Front and rear climate entities with setpoint, mode, and fan control over Bluetooth, confirmed by LIN PID37
- Two-zone HVAC room temperature, setpoint, mode, phase, operating state, fan,
  and compressor-lockout telemetry from LIN
- Timed slide estimates and optional awning current sensing

Generator cumulative runtime now prefers validated LIN PIDBA telemetry with
Bluetooth fallback.

## Transport behavior

The integration automatically discovers the co-located ESPHome LIN bridge and
prefers fresh LIN values field by field. If a LIN field is unavailable, the
integration falls back to Bluetooth where an equivalent value exists.

Set **ESPHome LIN bridge ID** in the integration options to the bridge YAML's
`lin_bridge_id` to bind the coach to that bridge. Configure an explicit binding
when a second bridge or coach is connected to the same Home Assistant instance.
Automatic binding works with a single coach and refuses to switch to another
bridge after seeing a second bridge ID.

With bridge firmware v0.6.6 and its native ESPHome actions configured, the patio
awning, awning light, water heater, and water pump prefer LIN. The smart awning
uses its motor-current sensor for the Carefree flip. Bluetooth handles a
command if LIN is unavailable before sending or confirms that it sent
nothing. An ambiguous result or safety refusal ends the request.

Bridge firmware v0.6.7 adds the bedroom, sofa, and wardrobe slide actions. The
same LIN preference and Bluetooth fallback apply when those actions are
configured. The travel timer applies to both transports.

With bridge firmware v0.6.8 and its native generator action configured, manual
Start and Stop and the managed AutoStart and AutoStop actions also prefer LIN.
The bridge acknowledges the command through PIDBA. AutoStart and AutoStop
can continue after that acknowledgement.

Since v5.5.24, Bluetooth commands use short-lived command-only sessions when
fresh LIN feedback can confirm the result and no monitor connection is active.
Existing connections are reused; subscribed Bluetooth fallback remains available
when LIN feedback is unavailable. Held movements keep one session through release.

The integration releases its idle Bluetooth connection when the complete
LIN command set is available. If the bridge or an action becomes unavailable,
the integration reconnects to Bluetooth and logs the outage. It logs recovery
and releases Bluetooth after any active Bluetooth command finishes. The
`LIN Command Path Problem` diagnostic binary sensor reports bridge selection,
heartbeat, or bus-traffic problems. `LIN Generator Command Problem` reports
persistent stale PIDBA generator feedback or a missing generator action.
`LIN Output and Motion Command Problem` handles persistent stale PID32 feedback
or missing output and motion actions. The two feedback diagnostics allow six
seconds for short gaps and clear on recovery. Each command checks live availability
before sending.

Rotating PIDBA, PID32, PIDEC, and PID37 broadcasts retain their last valid state
for 30 seconds while the bridge heartbeat remains healthy. If the event
heartbeat stops, LIN telemetry becomes unavailable after four seconds.

The LIN transport sensor's `lin_source_feedback` attribute lists the core,
output and motion, power, and both HVAC sources. Each source reports
`Fresh`, `Last known`, or `Unavailable`, plus a count and timestamp for
fresh-to-stale transitions while the bridge is still sending snapshots. The
counts reset when the integration restarts.

PID1F and PID5E are the fast command-intent channels. Firmware v0.6.3 folds
their request and accepted/active forms into one edge-driven event stream,
ignores repeated hold traffic, and publishes a release only for the motion
channel that was active. The integration uses that event to show toggles and
movement immediately, regardless of whether the action began in Home
Assistant, at the touchscreen, or through the Wireless TP path.

PID32 remains authoritative confirmation. If it does not confirm an intent
within 45 seconds, the temporary requested state expires back to telemetry.
With older firmware that lacks intent events, Home Assistant commands retain
the v5.5.5 local provisional-state fallback.

## Installation

### HACS

1. In HACS Custom repositories, add `https://github.com/jfmoots/Precision_Plex` with category **Integration**.
2. Install **Precision Plex**.
3. Restart Home Assistant.
4. Add Precision Plex from **Settings > Devices & services**.

### Manual

Copy `custom_components/precision_plex` into the Home Assistant
`custom_components` directory, restart Home Assistant, and add the integration
from **Settings > Devices & services**.

For updates, install the desired release through HACS or replace the integration folder, then restart Home Assistant. Reloading YAML does not load Python integration changes.

### Initial pairing and maintenance

Close the vendor app and select the discovered Precision Plex controller. On the wall panel, open **Setup → Wireless → Pair with Mobile**. The pairing window is brief; follow the setup form and reactivate it as needed until pairing completes.

The integration's Configure options provide **ESPHome LIN bridge ID**, **ESPHome LIN injector ID (optional)** and **Re-pair this Precision Plex controller**. Re-pairing rebuilds the host's Bluetooth pairing record and reloads the integration; use it after an adapter change or broken bond rather than adding a duplicate entry.

### HVAC requirements

Climate controls require a paired Wireless TP, fresh LIN PID37 feedback, and the short-lived Bluetooth command path. The Bluetooth-only installation does not provide climate feedback. Front Heat supports Heat Pump, Furnace, and Auto Heat; rear Heat uses Heat Pump.

See [HVAC controls and validation](docs/hvac.md) for fan choices, HomeKit behavior, and unresolved hardware checks. Battery-only transitions and power-aware controls remain outside the validated release scope. The Workbench has also recorded generator-powered operation while the **120 V AC Present** flag remained off.

## Tested coach

Development and validation are based on a **2022 Forest River Georgetown GT5
34M5** using the Precision Plex profile:

```text
Model_Georgetown_GT_34M5_w_2AC
```

Other coaches may use different circuits, commands, tanks, slides, or profiles.

## Slide timing

See [position tracking](docs/position_estimation.md) for timing, recovery and endpoint controls.

## Diagnostics

Operational telemetry and connection status remain enabled. High-frequency BLE
packet timestamps, counters, rejection details, and forensic logs are disabled
by default to reduce Home Assistant Activity and recorder traffic. They can be
re-enabled temporarily from the entity registry for troubleshooting. Detailed
redacted information is also available through **Download diagnostics**.

The internal snapshot event is live transport rather than useful history. To
keep Recorder from storing it, add this event type to the existing Recorder
exclusions and restart Home Assistant:

```yaml
recorder:
  exclude:
    event_types:
      - esphome.precision_plex_lin_snapshot
```

## Release history

See [CHANGELOG.md](CHANGELOG.md) for consolidated milestones. Detailed release
descriptions remain available with the corresponding GitHub releases.

## Safety

Slides, awnings, generators, water heaters, and other RV equipment control real
physical systems. Maintain line-of-sight during movement, preserve factory
controls and interlocks, and follow the vehicle and equipment manufacturers'
safety instructions.

### Separate LIN receiver and injector

For a dedicated [PMM receiver](https://github.com/jfmoots/esphome_precision_plex_lin/tree/receiver-stable),
use **Configure** on the existing Precision Plex entry. Enter the receiver's
bridge ID (default `pmm-lin-rx`) and the original wireless TP bridge ID as
the injector. Keep Bluetooth re-pairing unchecked. Leave the injector field
blank for the original single-bridge behavior.

The integration consumes telemetry and observed commands only from the selected
receiver's `esphome.precision_plex_pmm_snapshot` events. The injector's
`esphome.precision_plex_lin_snapshot` events supply readiness and request
results. Both must be fresh for native LIN actions. Existing Bluetooth
fallback rules still apply. Loss of the injector does not invalidate PMM
telemetry. To revert, clear both IDs for a single auto-discovered legacy
bridge, or select the original bridge and clear the injector. Keep the
existing integration and device registrations throughout.

### Adaptive slide timing

Each direction uses the observer’s smoothed duration once the last three accepted full trips and the learned duration are within 10% of the three-trip median. Restored samples count, but a seeded estimate alone does not. Missing, offline or inconsistent timing falls back to the configured value. Cover attributes `open_timing_source` and `close_timing_source` show the selection. These rates affect estimated position and intermediate targets. Full commands keep the existing CAN stop logic and configured fallback limits. Jog duration and awning control are unchanged.
