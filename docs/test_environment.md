# Test Environment

## Primary Development Platform

```text
2022 Forest River Georgetown GT5 34M5
```

System:

```text
Precision Circuits Precision Plex
Precision Circuits Wireless TP Monitor
```

## Recorded validation scope

The feature list below records reference-coach observations, not a guarantee for
every transport, power source, or coach layout. The released behavior is described
in the [README](../README.md) and [architecture](architecture.md).

## Reference functions

- Awning Light
- Water Pump
- Water Heater
- Generator Start
- Generator Stop
- Generator AutoStart
- Generator AutoStop
- Generator Running telemetry
- Generator Runtime telemetry
- Generator Status telemetry
- Generator Will Not Start status
- Coach Battery telemetry
- Fresh Water Tank telemetry
- Grey Water Tank telemetry
- Black Water Tank telemetry
- LP Gas telemetry
- Awning Extend
- Awning Retract
- Bed Slide Extend
- Bed Slide Retract
- Wardrobe Slide Extend
- Wardrobe Slide Retract
- Sofa Slide Extend
- Sofa Slide Retract
- Position estimation
- Wall-panel tracking
- Bidirectional synchronization
- Front and rear HVAC setpoint writes, Next Mode cycles, and Cool-mode Next Fan cycles with PID37 confirmation

For direct climate selection, HomeKit behavior, battery-only limits, and deferred
checks, see [HVAC controls and validation](hvac.md). The LIN Workbench contains
later observations and local experiments beyond the published release.

## Validation Methods

The project used:

- Precision Plex wall panel observation
- Precision Plex iOS app observation
- Bluetooth PacketLogger captures
- Controlled tank probe jumper testing
- Controlled generator start/run/stop testing
- Controlled failed AutoStart testing
- Home Assistant log validation
- Live Home Assistant entity testing

## Feature Availability Notes

The following items were checked and are not available in the Precision Plex mobile app for the reference coach:

- HVAC / thermostat controls
- Generator fault-code details beyond the decoded generator status field
- Shore power telemetry
- Inverter telemetry
- Tank heater controls
- Water heater telemetry
- Native slide position telemetry
- Native awning position telemetry

These are limitations of the captured vendor-app profile, not the current
integration scope. The integration now adds LIN power and HVAC telemetry,
front/rear climate control, water-heater output-state feedback, timed slide
position estimates, and current-sense awning endpoints. It does not turn the tank-heater
telemetry into a control or provide native factory position telemetry.

## Coach-Specific Notes

Precision Plex installations vary by manufacturer, model, year, and option package.

Different coaches may expose different:

- Slide rooms
- Lighting zones
- Generator controls
- Water system controls
- Tank monitoring functions
- Specialty accessories

Current support should be considered verified for the Georgetown GT5 34M5 reference coach.

Other coaches may require additional state mapping and command decoding.


## Official Precision Plex App Diagnostic Context

Observed from the official Precision Plex app diagnostic log:

```text
Model_Georgetown_GT_34M5_w_2AC
STM Version: 4
App Version: 5.06.01
File Version: 3.989
hvacSupportOnApp false
hvacSendsHeatPumpBits false
```

These diagnostics confirm the tested coach profile and the absence of HVAC support in the official app for this coach.
