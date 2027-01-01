# Architecture

This guide describes the current v5.5.29 integration. The earlier persistent-Bluetooth design is part of the [release history](../CHANGELOG.md).

## Transport model

```text
Precision Plex controller / coach LIN bus
    ├── ESPHome LIN bridge ── snapshots and native actions ── Home Assistant
    └── Wireless TP monitor ── Bluetooth commands / notifications ── Home Assistant
```

The coordinator merges telemetry field by field. Fresh LIN values take priority; Bluetooth is a fallback where equivalent data is decoded. Some features, including climate entities, require LIN feedback and have no Bluetooth-only telemetry equivalent.

With [separate receiver and injector IDs](../README.md#separate-lin-receiver-and-injector), the PMM snapshot supplies telemetry and observed intent. Only the wireless TP node may acknowledge native command requests. Each has an independent heartbeat timeout. Without an injector ID, a single bridge retains both roles.

Native LIN actions are preferred for supported outputs, motion, and generator commands when the bridge and the required action/feedback are healthy. Bluetooth fallback is allowed when LIN was unavailable before sending or explicitly reports that nothing was sent. An ambiguous result or safety refusal ends the request rather than risking a duplicate action.

See the [README transport guide](../README.md#transport-behavior) for bridge version requirements and freshness limits.

## Bluetooth lifetime

Bluetooth is no longer required to stay connected continuously:

- With the complete LIN command path healthy, the idle Bluetooth monitor is released.
- When fresh LIN feedback can confirm a Bluetooth command and there is no active monitor connection, the coordinator uses a short-lived command-only session.
- An existing Bluetooth connection is reused. Subscribed monitoring remains available when LIN feedback is unavailable.
- A held awning or slide movement retains one session through release. Stop prevents a held command from being resent after reconnect.
- HVAC writes require fresh PID37 feedback and an idle Bluetooth monitor; they use the short-lived path.

The Wireless TP appears to support only one active Bluetooth client. The vendor app may be unable to connect while Home Assistant holds a session. Short-lived writes reduce connection occupancy; they do not guarantee simultaneous client access.

## State and confirmation

Fast PID1F/PID5E command intents provide provisional output/motion state. PID32 or Bluetooth 02BB feedback confirms that state. The current PID32 command-confirmation window is **45 seconds**, superseding the earlier 12-second window. Older bridge firmware retains the local Home Assistant provisional-state fallback.

Generator commands use PIDBA feedback. Acknowledging a managed AutoStart/AutoStop request does not mean the sequence has finished. Climate commands are checked against PID37 after each step; Bluetooth delivery alone is not HVAC confirmation.

LIN source freshness, command-path health, and raw diagnostics are separate. The integration can retain a last-known source value while still refusing a command that requires fresh feedback.

## Covers and climate

Slides use elapsed command time with independent extend and retract durations.

See [position tracking](position_estimation.md).

The smart patio awning combines controller motion feedback with optional motor-current endpoint detection. A retract timeout without a seat event produces unknown position and `awning_close_unconfirmed`. See [smart awning control](SMART_AWNING_CONTROL.md).

Front and rear climate entities are profile-specific. See [HVAC controls and validation](hvac.md) for supported selections and open hardware checks.

## Coach profiles

Only the Georgetown GT5 34M5 profile is currently registered. Its mappings define circuits, commands, and supported HVAC cycles. A different coach needs validated mappings, not just a different display name. See [coach profiles](coach_profiles.md).
