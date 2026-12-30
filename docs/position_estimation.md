# Timed slide positions

The bedroom, sofa and wardrobe covers retain their last displayed percentage on restart. Old motor counts and endpoint pairs are ignored. During a command the estimate advances by elapsed seconds divided by the configured full travel time for that direction. A move from 25% to 75% requests half the open time. A completed timed move uses its requested target. Stop leaves an elapsed estimate.

HA also tracks direction changes reported by the coach after observing idle. A LIN or Bluetooth direction bit indicates a command. It cannot establish physical travel. A failed start, obstruction, interrupted connection or movement while HA is offline can leave the estimate wrong.

## Setup and recovery

1. Check the physical slide position and clear the area. Supervise each move and keep Stop accessible.
2. At a verified endpoint use **Reset Fully Retracted** or **Reset Fully Extended**. These update the estimate without requesting travel.
3. Set Open Seconds and Close Seconds independently for each slide. [Reference values](reference_calibrations.md) are starting points.
4. Standard controls disable the direction already at its estimated endpoint. Manual jog bypasses the estimate for the configured interval. Check clearance before using it.

The slide attributes are `position_source` (`time`), `slide_control_method` (`Timed`), `estimated_position`, `open_full_seconds`, `close_full_seconds` and `jog_seconds`. Remove dependencies on the old quadrature and motion-verification attributes. The [awning](SMART_AWNING_CONTROL.md) retains separate current-sense behavior.
