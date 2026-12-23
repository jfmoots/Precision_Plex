# Precision Plex v5.5.27 — Coordinated HVAC sessions and slide feedback protection

Publishes the HVAC behavior previously installed locally, together with the v5.5.26 slide feedback fix, so a HACS installation preserves both.

- Adds `precision_plex.set_hvac` for an ordered mode, Fahrenheit setpoint, and fan request.
- Keeps one command-only Pi Bluetooth connection across all HVAC request steps and PID37 confirmations. Registers confirmation listeners before writes, handles unexpected feedback, and waits 600 ms after mode changes for remembered setpoints.
- Preserves the optional bridge HVAC interface. It requires an explicit fresh capability advertisement and a corresponding native action. Pi fallback requires a correlated zero-write `not_sent` response and an unchanged baseline; uncertain outcomes are never replayed.
- Existing RC7 firmware continues using the Pi path. No bridge firmware merge or update is needed.
- Includes calibrated-slide travel rejection and retained position on missing encoder feedback, plus feedback-loss monitoring during commands.

All 73 integration tests passed using simulated transport and feedback. Additional coverage verifies shared session lifetime, coordinated setting order, no-op/invalid requests, uncertain delivery, and bridge response handling. Prior stationary checks confirmed encoder startup reporting and HA reconnects. No new physical HVAC commands or slide movement tests were performed. Cold power-loss and compatible bridge HVAC execution remain unverified.
