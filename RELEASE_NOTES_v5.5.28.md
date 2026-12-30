# Precision Plex v5.5.28 - Timed slide controls

Bedroom, sofa and wardrobe covers now estimate position from elapsed command time and the existing per-direction travel settings. This removes the slide encoder requirement, calibration subscriptions and three-second no-movement check. Existing cover IDs, jog controls, HVAC features and awning current sensing are preserved.

**Supervise travel.** A command can continue for the requested time even if a slide never starts. Stop immediately if travel is abnormal. After upgrading, verify each physical endpoint and correct the displayed estimate with the matching reset button. Review automations that relied on encoder attributes.

The standard HA buttons follow estimated endpoints. Manual jog remains available. The bridge update is independent.
