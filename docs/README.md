# Precision Plex documentation

These guides describe the current **v5.5.25** integration for the Georgetown GT5 34M5 reference coach. The [main README](../README.md) covers installation, pairing, features, and transport requirements.

## Operation and setup

- [Architecture and transport selection](architecture.md)
- [HVAC controls, coach observations, and open checks](hvac.md)
- [Hardware requirements](HARDWARE.md)
- [Cover position and encoder calibration](position_estimation.md)
- [Smart slide telemetry](SMART_SLIDE_TELEMETRY.md)
- [Smart current-sense awning control](SMART_AWNING_CONTROL.md)
- [Reference calibrations](reference_calibrations.md)
- [Mobile dashboard example](mobile_dashboard.md)

## Profiles, telemetry, and development

- [Supported coach profiles](coach_profiles.md)
- [Georgetown GT5 34M5 reference coach](coaches/georgetown_gt5_34m5.md)
- [Test environment and validation limits](test_environment.md)
- [Telemetry validation](telemetry_validation.md)
- [Contribution guide and regression checks](contribution_guide.md)
- [Protocol overview](protocol_overview.md)
- [Bluetooth characteristics](ble_characteristics.md)
- [Command mapping](command_mapping.md)
- [Bluetooth state mapping](state_mapping.md)

## Releases and research

The [changelog](../CHANGELOG.md) is the current release index. [GitHub Releases](https://github.com/jfmoots/Precision_Plex/releases) contains published downloads. [Archived release history](release_history.md) and root-level versioned release notes describe older versions and may contain superseded behavior.

The reference installation's LIN Workbench contains ongoing observations and experiments. Findings summarized in [the HVAC guide](hvac.md) were reviewed on December 21, 2026. Local tests, experimental bridge paths, and pre-release firmware are not automatically released integration features.
