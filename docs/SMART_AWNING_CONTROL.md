# Smart Current Sense Awning Control

Optional ESP32 + ACS758 current sensing can provide physical awning event detection.

Extension sequence:
- Extend
- Detect arm lock current threshold
- 100ms overrun
- 4000ms fabric tighten retract
- Stop and set position 100%

Retraction sequence:
- Retract
- Detect seated awning current threshold
- Stop and set position 0%

If the smart retract reaches its safety timeout without a confirmed seat
event, the integration stops the command and reports an unknown awning position
with the `awning_close_unconfirmed` attribute set. Home Assistant restores that
status across a restart. A later current-sense endpoint event confirms position.

If telemetry is unavailable, the integration automatically falls back to traditional time-based operation.
