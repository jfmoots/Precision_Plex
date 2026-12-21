# Contribution Guide

## Goal

Help expand Precision Plex support across additional coaches and functions.

## Useful Contribution Types

- New command packet captures
- New state bit mappings
- Coach-specific function lists
- Travel-time values
- Bug reports
- Dashboard examples
- Documentation improvements

## Suggested Reverse-Engineering Workflow

1. Capture BLE traffic while using the Precision Circuits app.
2. Activate one function at a time.
3. Record the physical action performed.
4. Identify command writes to the control characteristic.
5. Identify matching state changes in `02BB` notifications.
6. Validate from Home Assistant.
7. Document the coach model, year, floorplan, and option package.

## Good Capture Notes

Example:

```text
Coach: 2022 Forest River Georgetown GT5 34M5
Function: Bed Slide
Action: Extend for 5 seconds, wait, retract for 5 seconds
Result:
- Out release: ...
- Out hold: ...
- In release: ...
- In hold: ...
- State word/bit: ...
```

## Current contribution targets

Sofa and Wardrobe slides, generator controls, tank monitoring, and Georgetown HVAC are already implemented. Useful additions include validated mappings for other coach layouts, additional lighting circuits, unresolved HVAC power/transition checks, and transport regressions. See [HVAC validation limits](hvac.md#open-checks).

Label each finding as observed, inferred, implemented, or pending. Keep experimental bridge paths separate from released integration behavior, and include the integration and bridge versions.

## Automated checks

Run from the repository root in an isolated environment with Home Assistant and the manifest's Bluetooth requirements installed:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install homeassistant==2026.9.4 bleak-retry-connector==4.7.1 aiousbwatcher==1.1.2 serialx==1.10.0 aiohasupervisor==0.6.0
python -m unittest discover -s tests -p 'test_*.py'
```

Use a Python version supported by the selected Home Assistant release. The documentation review used Python 3.14 and Home Assistant 2026.9.4; this is a test environment, not a declared minimum supported version.

These tests use simulated transport and coach feedback. They do not operate real equipment or prove radio reliability. Follow [hardware validation guidance](test_environment.md) for functional changes.
