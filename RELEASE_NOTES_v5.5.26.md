# Precision Plex v5.5.26 — Slide encoder feedback recovery

Calibrated slides no longer silently switch to timed travel when encoder readings are missing. Previously, a failed start with unavailable counts could advance the estimated position and shorten the next command incorrectly.

- Rejects Open, Close, Set Position, and Jog before dispatch when calibrated encoder feedback is missing. Stop remains available.
- Preserves the last encoder position during feedback loss and exposes `encoder_feedback_missing` and `position_source: quadrature_unavailable`.
- Checks feedback availability throughout an active command, including short jogs and after successful startup verification, and requests release if readings disappear.
- Preserves the existing three-second startup movement check and uncalibrated timing-only behavior.
- Documents `publish_initial_value: true` and explicit counter restoration for each slide telemetry node. Node firmware must be configured and installed separately.

All 53 integration regression tests passed using simulated commands and feedback. Stationary validation on the reference coach confirmed restored counts after all three telemetry-node firmware reboots and HA reconnects. No slide movement commands were sent. Cold power interruption, physical movement, and the original bus-level startup failure remain outside this validation.

This release does not change LIN bridge firmware or resolve the outstanding bridge startup investigation.
