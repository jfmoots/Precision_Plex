# Precision Plex v5.5.29 - Separate LIN telemetry and command routing

Use a dedicated PMM receiver for LIN telemetry while the wireless TP bridge handles command injection, local timing and acknowledgments. LIN Workbench reports independent receiver and injector health.

Existing single-bridge installations keep their current behavior. For split operation, install the [v0.6.12 receiver](https://github.com/jfmoots/esphome_precision_plex_lin/releases/tag/v0.6.12) and configure the existing Precision Plex entry. Set the bridge ID to the receiver and the injector ID to the wireless TP node. Keep Bluetooth re-pairing off. No entity migration is required.

The integration checks both paths before dispatching native LIN commands. Loss of the injector does not invalidate fresh PMM readings. The tested v0.6.11 injector can stay installed.
