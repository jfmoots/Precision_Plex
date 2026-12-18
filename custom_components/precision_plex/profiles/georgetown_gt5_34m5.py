"""Georgetown GT5 34M5 coach profile.

This profile contains the mappings that were hardcoded in Precision Plex v4.0.3.
Keeping them here preserves the existing behavior while making future coach
profiles possible.
"""

from __future__ import annotations

STATE_BITS = {
    "awning_light": {
        "name": "Awning Light State",
        "word_index": 0,
        "bit": 0x0100,
        "device_class": "light",
    },
    "awning_in": {
        "name": "Awning In Active",
        "word_index": 0,
        "bit": 0x0002,
        "device_class": "moving",
    },
    "awning_out": {
        "name": "Awning Out Active",
        "word_index": 0,
        "bit": 0x0004,
        "device_class": "moving",
    },
    "water_heater": {
        "name": "Water Heater State",
        "word_index": 0,
        "bit": 0x1000,
        "device_class": "power",
    },
    "water_pump": {
        "name": "Water Pump State",
        "word_index": 0,
        "bit": 0x8000,
        "device_class": "power",
    },
    "bed_slide_out": {
        "name": "Bed Slide Out",
        "word_index": 1,
        "bit": 0x1000,
        "device_class": "moving",
    },
    "bed_slide_in": {
        "name": "Bed Slide In",
        "word_index": 1,
        "bit": 0x0800,
        "device_class": "moving",
    },
    "wardrobe_slide_out": {
        "name": "Wardrobe Slide Out",
        "word_index": 1,
        "bit": 0x0400,
        "device_class": "moving",
    },
    "wardrobe_slide_in": {
        "name": "Wardrobe Slide In",
        "word_index": 1,
        "bit": 0x0200,
        "device_class": "moving",
    },
    "sofa_slide_out": {
        "name": "Sofa Slide Out",
        "word_index": 1,
        "bit": 0x0100,
        "device_class": "moving",
    },
    "sofa_slide_in": {
        "name": "Sofa Slide In",
        "word_index": 0,
        "bit": 0x0080,
        "device_class": "moving",
    },
}


CONTROL_CHARACTERISTIC_UUID = "03726f62-6f74-7061-6a61-6d61732e6361"

AWNING_LIGHT_ON = bytes.fromhex(
    "55 1D 10 0B 00 3F 00 00 00 00 00 00 00 00 00 34"
)

AWNING_LIGHT_OFF = bytes.fromhex(
    "55 1D 10 0B 00 00 00 00 00 00 00 00 00 00 00 73"
)

COMMAND_PAYLOADS = {
    "awning_light_on": AWNING_LIGHT_ON,
    "awning_light_off": AWNING_LIGHT_OFF,
}


# The first frame toggles the light. The second returns the command to idle.
# Keep the legacy ON/OFF names above for callers that import them.
AWNING_LIGHT_PRESS = AWNING_LIGHT_OFF
AWNING_LIGHT_RELEASE = AWNING_LIGHT_ON

AWNING_LIGHT_TAP_SEQUENCE = [
    AWNING_LIGHT_PRESS,
    AWNING_LIGHT_RELEASE,
]

WATER_PUMP_TAP = bytes.fromhex(
    "55 1D 10 0B 00 07 00 00 00 00 00 00 00 00 00 6C"
)

WATER_HEATER_TAP = bytes.fromhex(
    "55 1D 10 0B 00 04 00 00 00 00 00 00 00 00 00 6F"
)

AWNING_OUT_RELEASE = bytes.fromhex(
    "55 1D 10 0B 00 0A 00 00 00 00 00 00 00 00 00 69"
)
AWNING_OUT_HOLD = bytes.fromhex(
    "55 1D 10 0B 00 0A 00 01 00 00 00 00 00 00 00 68"
)
AWNING_IN_RELEASE = bytes.fromhex(
    "55 1D 10 0B 00 09 00 00 00 00 00 00 00 00 00 6A"
)
AWNING_IN_HOLD = bytes.fromhex(
    "55 1D 10 0B 00 09 00 01 00 00 00 00 00 00 00 69"
)

# Bed slide command packets captured from the Precision iOS app.
BED_SLIDE_OUT_RELEASE = bytes.fromhex(
    "55 1D 10 0B 00 14 00 00 00 00 00 00 00 00 00 5F"
)
BED_SLIDE_OUT_HOLD = bytes.fromhex(
    "55 1D 10 0B 00 14 00 01 00 00 00 00 00 00 00 5E"
)
BED_SLIDE_IN_RELEASE = bytes.fromhex(
    "55 1D 10 0B 00 13 00 00 00 00 00 00 00 00 00 60"
)
BED_SLIDE_IN_HOLD = bytes.fromhex(
    "55 1D 10 0B 00 13 00 01 00 00 00 00 00 00 00 5F"
)

# Wardrobe slide command packets captured from the Precision iOS app.
WARDROBE_SLIDE_OUT_RELEASE = bytes.fromhex(
    "55 1D 10 0B 00 12 00 00 00 00 00 00 00 00 00 61"
)
WARDROBE_SLIDE_OUT_HOLD = bytes.fromhex(
    "55 1D 10 0B 00 12 00 01 00 00 00 00 00 00 00 60"
)
WARDROBE_SLIDE_IN_RELEASE = bytes.fromhex(
    "55 1D 10 0B 00 11 00 00 00 00 00 00 00 00 00 62"
)
WARDROBE_SLIDE_IN_HOLD = bytes.fromhex(
    "55 1D 10 0B 00 11 00 01 00 00 00 00 00 00 00 61"
)

# Sofa slide command packets captured from the Precision iOS app.
# Sofa OUT uses command id 0x0010. The app sends 0000 once, then repeats 0001 while held.
SOFA_SLIDE_OUT_RELEASE = bytes.fromhex(
    "55 1D 10 0B 00 10 00 00 00 00 00 00 00 00 00 63"
)
SOFA_SLIDE_OUT_HOLD = bytes.fromhex(
    "55 1D 10 0B 00 10 00 01 00 00 00 00 00 00 00 62"
)
# Sofa IN uses command id 0x000F. The app sends 0000 once, then repeats 0001 while held.
SOFA_SLIDE_IN_RELEASE = bytes.fromhex(
    "55 1D 10 0B 00 0F 00 00 00 00 00 00 00 00 00 64"
)
SOFA_SLIDE_IN_HOLD = bytes.fromhex(
    "55 1D 10 0B 00 0F 00 01 00 00 00 00 00 00 00 63"
)


# Generator momentary command packets captured from the Precision iOS app.
# Safety interlocks are implemented in button.py using live generator_running telemetry.
GENERATOR_START_PRESS = bytes.fromhex(
    "55 1D 10 0B 00 3E 02 00 00 00 00 00 00 00 00 33"
)
GENERATOR_STOP_PRESS = bytes.fromhex(
    "55 1D 10 0B 00 3E 03 00 00 00 00 00 00 00 00 32"
)
GENERATOR_AUTO_START_PRESS = bytes.fromhex(
    "55 1D 10 0B 00 3E 0A 00 00 00 00 00 00 00 00 2B"
)
GENERATOR_AUTO_STOP_PRESS = bytes.fromhex(
    "55 1D 10 0B 00 3E 0B 00 00 00 00 00 00 00 00 2A"
)
GENERATOR_RELEASE = bytes.fromhex(
    "55 1D 10 0B 00 3F 00 00 00 00 00 00 00 00 00 34"
)

GENERATOR_START_SEQUENCE = [
    GENERATOR_START_PRESS,
    GENERATOR_RELEASE,
]

GENERATOR_STOP_SEQUENCE = [
    GENERATOR_STOP_PRESS,
    GENERATOR_RELEASE,
]

GENERATOR_AUTO_START_SEQUENCE = [
    GENERATOR_AUTO_START_PRESS,
    GENERATOR_RELEASE,
]

GENERATOR_AUTO_STOP_SEQUENCE = [
    GENERATOR_AUTO_STOP_PRESS,
    GENERATOR_RELEASE,
]


PROFILE = {
    "id": "georgetown_gt5_34m5",
    "name": "Georgetown GT5 34M5",
    "manufacturer": "Forest River",
    "platform": "Precision Plex Wireless TP Monitor",
    "state_bits": STATE_BITS,
    "hvac_zones": {
        1: {"name": "Front", "mode_cycle": (0x20, 0x00, 0x11, 0x12, 0x10), "default_heat": 0x10},
        2: {"name": "Rear", "mode_cycle": (0x21, 0x01, 0x11), "default_heat": 0x11},
    },
    "command_payloads": COMMAND_PAYLOADS,
    "awning_light_tap_sequence": AWNING_LIGHT_TAP_SEQUENCE,
    "water_pump_tap": WATER_PUMP_TAP,
    "water_heater_tap": WATER_HEATER_TAP,
    "generator_start_sequence": GENERATOR_START_SEQUENCE,
    "generator_stop_sequence": GENERATOR_STOP_SEQUENCE,
    "generator_auto_start_sequence": GENERATOR_AUTO_START_SEQUENCE,
    "generator_auto_stop_sequence": GENERATOR_AUTO_STOP_SEQUENCE,
}
