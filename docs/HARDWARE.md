# Hardware and integration requirements

## Base integration

The reference system is a 2022 Forest River Georgetown GT5 34M5 with a Precision Circuits Wireless TP monitor. Initial setup requires the wall panel's **Pair with Mobile** mode and a working Home Assistant Bluetooth path. See [installation and pairing](../README.md#installation).

The only registered coach profile is Georgetown GT5 34M5. Other layouts may use different command IDs, state bits, and equipment. See [coach profiles](coach_profiles.md).

## Optional LIN bridge

The companion [ESPHome Precision Plex LIN bridge](https://github.com/jfmoots/esphome_precision_plex_lin) supplies LIN snapshots and supported native command actions. Follow that repository's hardware and firmware instructions for the bridge.

The integration can monitor and control its decoded Bluetooth functions without a bridge. LIN-only telemetry and climate entities require the corresponding live bridge feedback. Native LIN commands also require their ESPHome actions to be available.

Set **ESPHome LIN bridge ID** to the bridge YAML's `lin_bridge_id` when multiple bridges or coaches share Home Assistant. See [transport behavior](../README.md#transport-behavior) for firmware milestones and fallback rules.

## Optional awning current sensing

The reference smart-awning installation uses an ESP32 and ACS758 motor-current sensor. The earlier GPIO34 reference was an installation-specific ADC assignment, not a complete wiring design.

Current sensing enables arm-lock and seated-endpoint detection. Thresholds and timing settings are exposed as integration Number entities. See [smart awning control](SMART_AWNING_CONTROL.md).

## Optional slide encoders

ESPHome nodes decode the two motors' quadrature feedback on the reference Lippert/Schwintek installation. GPIO assignments depend on the node configuration and board. See [smart slide telemetry](SMART_SLIDE_TELEMETRY.md) and [calibration](position_estimation.md).

Keep factory controls and interlocks intact. Maintain line-of-sight during slide and awning movement, and use the equipment manufacturer's installation and operating instructions.
