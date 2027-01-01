# Slide travel observation

Observe sofa, wardrobe and bedroom travel independently. Track cumulative drive time across pauses, estimate position through reversals, and compare LIN release with CAN stop. Only qualifying continuous runs from an inferred opposite endpoint train the direction-specific model. Estimates and recent history survive restart with reduced confidence.

Install through HACS and restart Home Assistant. Pair with the [v0.6.15 combined receiver](https://github.com/jfmoots/esphome_precision_plex_lin/releases/tag/v0.6.15) and update the [Precision Plex Workbench](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.15/dashboards/lin_workbench.yaml) or the [Slides view](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.15/dashboards/sofa-diagnostics-view.yaml). Existing covers, timers, padding and command injection are unchanged. Without CAN telemetry the new sensors wait for data. Inferred positions are estimates.

The observer uses sensor.precision_plex_lin_receiver_{slide}_can_travel, cover.basement_precision_plex_{slide}_slide and binary_sensor.basement_precision_plex_{slide}_slide_in or _out. Use bed for bedroom in the binary sensor IDs. Match those entity IDs in HA. Reference times in seconds are sofa 30/28, wardrobe 18/17 and bedroom 26.36/22.54 for extension/retraction. These fixed seeds come from the reference coach.

## Receiver


Each CAN Travel text sensor carries phase, cycle number, direction (2 retract, 3 extend), start uptime in ms, drive ms and risk bits. Run updates arrive at 250 ms intervals. Stop duration comes from status frame arrival times. Wait lasts 2.2 s for post-stop health data, including a network report at least 500 ms after stopping. Done is final. A gap, offline or unknown state invalidates confidence. Flags 1, 2, 4 and 8 indicate active fault, output latch, nonzero status message and continuity risk. These are drive observations, not measurements of mechanical displacement.

## HA

Receiver uptime drives the estimate. LIN release minus observed CAN stop uses HA receipt timestamps, so small differences can reflect reporting latency. A negative result indicates an early release, which could be a manual stop or timer expiry. No timer is adjusted. Inferred stops require a held request, plausible timing and no flagged condition. Starts without a known position use the existing cover estimate when available. Across an interruption retain the estimate at reduced confidence. Only an uninterrupted traversal from the opposite inferred endpoint is eligible to learn. Initial duration tolerance is 18% for timer-based seeds and 9% for bedroom or calibrated samples. Reject changes beyond 10% of the recent median after three samples. First accepted sample replaces seed, subsequent weight is 25%. RestoreEntity retains the most recent 12 completed observations and 12 accepted times per direction. No physical endpoint sensor is available.
