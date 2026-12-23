# Georgetown HVAC controls and validation

## Released behavior

Precision Plex **v5.5.27** provides Front HVAC and Rear HVAC climate entities for the Georgetown GT5 34M5 profile. Entity IDs depend on the Home Assistant installation.

| Zone | Equipment and Heat selection |
| --- | --- |
| Front / zone 1 | Atwood A/C with two cooling fan speeds, Heat Pump, Furnace, and Auto Heat presets |
| Rear / zone 2 | Atwood A/C with two cooling fan speeds; Heat selects Heat Pump |

Both entities offer Off, Cool, and Heat, and setpoints from **45–100 °F** in one-degree steps. Home Assistant may display converted temperatures according to its unit settings. Fan selections are **off / low / high** in HVAC Off and **auto / low / high** in Cool. Heating modes do not expose manual fan selection.

The controller's mode cycle is zone-specific:

- Front: Cool → Off → Heat Pump → Furnace → Auto Heat → Cool.
- Rear: Cool → Off → Heat Pump → Cool.

Mode and fan selection advance through these cycles and verify each step. Setpoint writes also wait for confirmation. Requests are serialized across zones, and unexpected touchscreen changes abort a conflicting request.

## Required feedback and connection

A paired Wireless TP and fresh LIN PID37 feedback are required. HVAC has no Bluetooth-only telemetry fallback. The Pi command path requires an idle Bluetooth monitor and opens one short-lived command session for the entire request, including all mode/fan cycle steps and PID37 confirmations. It reports an error if it cannot use that path. It does not reconnect and replay an uncertain step.

PID37 supplies room temperature, selected mode, setpoint, fan selection, and operating status, including touchscreen changes. The integration waits up to six seconds for each expected feedback change. A Bluetooth write acknowledgment confirms delivery to Wireless TP, not that the HVAC setting applied.

The coach remembers separate Heat and Cool setpoints. The first frame after a mode change can briefly retain the outgoing target before the remembered target arrives. Requests include a 600 ms settling pause after each confirmed changed mode, including mode-only requests. This does not establish that all multi-step transitions are validated on hardware.

## Coordinated settings action

Use `precision_plex.set_hvac` to apply any supplied mode, setpoint, and fan selections in that order. Standard climate actions use the same controller. For example, replacing the entity ID with the installed front HVAC entity:

```yaml
action: precision_plex.set_hvac
target:
  entity_id: climate.front_hvac
data:
  hvac_mode: cool
  temperature_f: 73
  fan_mode: high
```

`temperature_f` is explicitly Fahrenheit, independent of the Home Assistant display unit. At least one setting is required. Fan choices are validated against the requested final mode before writing; Off supports off/low/high and Cool supports auto/low/high. Requests already satisfied by current feedback do not open a connection.

## Optional bridge HVAC interface

The integration also preserves the local bridge-delegation interface. It is used only when a fresh snapshot explicitly advertises `hvac_ble_capable` and the corresponding native action is available. The bridge action receives a request ID, baseline mode/setpoint/fan, desired values, and reserved sequence numbers.

Only a correlated `not_sent` response with exactly zero writes permits Pi fallback, and the PID37 baseline must still match before takeover. Busy, rejected, timed-out, malformed, mismatched, or uncertain outcomes do not trigger Pi replay. A correlated confirmed response accepts 1–7 writes; an already-satisfied response requires zero writes.

The reference RC7 firmware does not advertise this interface, so it continues using the Pi command path. Releasing v5.5.27 does not require a bridge firmware merge or update. Compatible bridge HVAC execution remains unverified in this release; response handling is covered by simulated tests.

## Recorded coach validation

The LIN Workbench's HVAC and Research notes, reviewed on December 21, 2026, record:

- Setpoint writes on both zones and touchscreen-to-Home-Assistant updates with Bluetooth disconnected.
- Complete Bluetooth Next Mode cycles on both zones, with PID37 confirmation.
- Bluetooth Next Fan cycles in Cool on both zones, preserving the other zone's selection.
- Separate, observed mode requests through the Home Assistant host on December 19. These do not complete the deferred paced multi-step rear transition test.
- An Apple Home setpoint write confirmed by PID37 while the front remained in Heat Pump.

These observations supplement the release notes. They are not a claim that every direct HA selection, power-source transition, or firmware combination has passed.

## Apple Home

Expose both entities through Home Assistant's HomeKit Bridge as thermostats. The Workbench records both accessories appearing in Apple Home.

Use Home Assistant's selected fan mode and PID37 for fan readback. In the recorded Auto test, Apple Home showed a 100% fan slider while HA reported Auto and PID37 showed idle. The slider percentage in Auto is not measured running speed.

## Power and operating-state limits

Battery-only mode transitions and Auto Heat behavior remain open validation areas. Power-aware controls discussed in the Workbench are not a released feature.

The Workbench's generator test found that **120 V AC Present could remain off while the coach had usable generator power**. The bit matched the recorded shore and battery observations but is not a proven indication of every AC power source. Do not infer that HVAC lacks usable power from this flag alone.

PID37 distinguishes selected fan settings from running status: the high nibble of B6 is the selected fan mode; the low nibble reflects operating status. Furnace phase is inferred from B5; furnace blower operation has not been confirmed in PID37.

## Open checks

- Direct selection through HA climate entities, including the fan cycle in HVAC Off.
- Paced rear Off → Heat Pump → Cool behavior; the Workbench marks that test deferred.
- Battery-only access to front Furnace through Next Mode, Auto Heat behavior, and power-aware command rules.
- Earlier unexpected HVAC mode changes, which remain unexplained despite later reconnect captures that did not reproduce them.
- Direct LIN HVAC command ownership and long-term behavior. The Pi path and optional bridge interface both describe Bluetooth HVAC writes, not native LIN thermostat writes.
- Independent hardware validation of the optional bridge Bluetooth interface and combined multi-step requests. The release adds simulated coverage and preserves existing local behavior; it does not claim new hardware validation.

The Workbench includes local experiments and pre-release bridge captures. Hardware observations must be tied to their tested integration/bridge combination; shipping the optional interface does not validate experimental bridge firmware.
