# Smart current-sense awning control

Optional ESP32 motor-current sensing supplies endpoint events for the reference patio awning. Without usable smart telemetry, the integration retains traditional time-based operation. See [hardware requirements](HARDWARE.md).

## Extension

1. Extend until the configured arm-lock current condition is confirmed.
2. Continue for the configured overrun (default **100 ms**).
3. Stop extension, then retract for the fabric-tighten interval (default **4000 ms**).
4. Stop and retain the synthetic fully-open endpoint.

The timing values are configurable Number entities, not fixed constants. Current thresholds, confirmation time, and initial current-ignore time also need to match the installed equipment.

## Retraction

Retract until a seated-endpoint current event is confirmed, stop, and set position to closed.

If the smart retract reaches its safety timeout without a confirmed seat event, it stops and reports **unknown position** with `awning_close_unconfirmed`. That status is restored across Home Assistant restarts. A later current-sense endpoint event can confirm position.

Neither a timing estimate nor a successful command write proves that the awning physically seated.

## Transport and endpoint tracking

Compatible native LIN motion actions are preferred when healthy; Bluetooth is a fallback only when no LIN command was sent. A held Bluetooth movement retains its connection through release. Current-sense endpoint events also update Home Assistant after wall-panel movement.

The integration protects confirmed endpoints from trailing motion telemetry until authoritative idle is reported. Preserve factory controls and observe movement directly during validation.
