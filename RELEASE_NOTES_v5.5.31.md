# Precision Plex v5.5.31 - Slide travel observation

Observe sofa, wardrobe and bedroom travel independently. Track cumulative drive time across pauses, estimate position through reversals, and compare LIN release with CAN stop. Only qualifying continuous runs from an inferred opposite endpoint train the direction-specific model. Estimates and recent history survive restart with reduced confidence.

Install through HACS and restart Home Assistant. Pair with the [v0.6.15 combined receiver](https://github.com/jfmoots/esphome_precision_plex_lin/releases/tag/v0.6.15) and update the [Precision Plex Workbench](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.15/dashboards/lin_workbench.yaml) or the [Slides view](https://github.com/jfmoots/esphome_precision_plex_lin/blob/v0.6.15/dashboards/sofa-diagnostics-view.yaml). Existing covers, timers, padding and command injection are unchanged. Without CAN telemetry the new sensors wait for data. Inferred positions are estimates.
