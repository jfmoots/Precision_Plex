# Coach profiles

The integration currently registers one profile: **Georgetown GT5 34M5**, ID `georgetown_gt5_34m5`.

The profile lives in [georgetown_gt5_34m5.py](../custom_components/precision_plex/profiles/georgetown_gt5_34m5.py). It defines Bluetooth command payloads, decoded state bits, generator sequences, and the front/rear HVAC equipment and mode cycles.

There is no user-selectable multi-coach profile picker. The integration loads the default registered Georgetown profile. Naming an entry for another coach does not change its circuit mappings.

See the [reference coach](coaches/georgetown_gt5_34m5.md) for observed equipment and validation scope.

## Adding another profile

Capture and validate the target coach's commands, feedback, equipment, and interlocks. Register a compatible profile in [profiles/__init__.py](../custom_components/precision_plex/profiles/__init__.py), and add regression coverage. HVAC zones should be included only after their mode and fan behavior is verified.

Bridge identity is separate from coach profile: **ESPHome LIN bridge ID** selects the telemetry/command bridge for an entry; it does not select a different coach layout. See [the contribution guide](contribution_guide.md).
