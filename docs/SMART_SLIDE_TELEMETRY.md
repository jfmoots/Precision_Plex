# Smart slide telemetry

Optional ESPHome quadrature nodes provide motor feedback for the reference coach's Bedroom, Sofa, and Wardrobe slides.

The reference Lippert harness has thin Hall-sensor wires separate from motor-power wiring: red for sensor power, black for sensor ground, and green/yellow for the quadrature channels. Confirm the actual equipment and electrical interface before connecting a node; this is not a complete wiring schematic.

The original node example assigned:

| Motor | Channel A | Channel B |
| --- | --- | --- |
| Motor 1 | GPIO18 | GPIO19 |
| Motor 2 | GPIO21 | GPIO22 |

These are installation-specific GPIO choices. Match the firmware and board in use.

The current integration uses **both signed motor counts** after two-endpoint calibration, preserving direction and zero crossings. Older aggregate travel telemetry remains supported during migration. After encoder calibration, missing feedback blocks travel and retains the last position; timing fallback remains available on uncalibrated installations. Configure both encoders with `publish_initial_value: true` so restored counts are published while stationary after startup.

Follow [position tracking and calibration](position_estimation.md). Reference counts are in [reference calibrations](reference_calibrations.md); use measured endpoints for the installed slide.
