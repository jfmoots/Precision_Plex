# Cover position and encoder calibration

## Position sources

Cover position uses `0%` for fully retracted/closed and `100%` for fully extended/open.

For Bedroom, Sofa, and Wardrobe slides, the current integration supports:

1. Signed counts from both ESPHome motor encoders after both signed endpoints have been calibrated.
2. Legacy quadrature travel telemetry and its learned endpoints until signed calibration is complete.
3. A time-based estimate when usable quadrature telemetry is unavailable.

The patio awning has its own timing and optional current-sense endpoint logic; see [smart awning control](SMART_AWNING_CONTROL.md). It does not use slide encoder calibration.

## Signed two-motor calibration

With the individual motor encoder entities available:

1. Fully retract the slide and allow counts to settle.
2. Press that slide's **Reset Fully Retracted** button.
3. Fully extend it, allow counts to settle, and press **Reset Fully Extended**.

These buttons record both motors at each endpoint. The integration infers each motor's extension direction independently and requires a measurable span from both motors. It preserves the learned endpoints across Home Assistant restarts.

Signed counts are used directly, including across encoder zero crossings. Each motor's travel is measured from its closed endpoint in the learned extension direction. Position uses the mean travel divided by the mean full stroke, clamped to 0–100%.

The signed endpoints are set by the operator. Existing legacy calibration remains in use until a complete signed calibration is available. Failed, interrupted, or no-motion requests preserve learned calibration.

## Legacy quadrature tracking

Before signed calibration is complete, the integration can use the ESPHome aggregate travel sensor:

```text
position = (travel_total - retracted_total) / full_travel * 100
```

Reset buttons persist legacy endpoints when the signed motor readings are unavailable. Successful full endpoint movements can learn legacy endpoints; jogs, intermediate targets, and interrupted movements do not.

Historical full-stroke counts and timing defaults are recorded in [reference calibrations](reference_calibrations.md). They are specific to the reference coach, not replacements for calibration on another installation.

## Timing fallback

Travel-time Number entities set the fallback estimate. Defaults are:

| Device | Open / Out | Close / In |
| --- | ---: | ---: |
| Patio Awning | 18 s | 25 s |
| Bedroom Slide | 28 s | 24 s |
| Wardrobe Slide | 18 s | 17 s |
| Sofa Slide | 32 s | 28 s |

Timing is an estimate, not measured travel. A restored estimate does not establish a physical endpoint.

## Diagnostics

Cover attributes identify the active source and calibration, including:

- `position_source`: `quadrature` or `time`.
- `quadrature_available` and `quadrature_calibrated`.
- `quadrature_signed_calibrated`.
- `quadrature_signed_retracted_counts` and `quadrature_signed_extended_counts`.
- Travel, full-stroke, synchronization-error, and delta values where available.

Synchronization error is diagnostic information; it does not replace factory motor synchronization or interlocks. See [hardware requirements](HARDWARE.md).
