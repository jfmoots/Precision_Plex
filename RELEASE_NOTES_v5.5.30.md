# Precision Plex v5.5.30 - Persistent slide positions and adjustable endpoint padding

Bedroom, wardrobe and sofa slides retain fractional position estimates across restarts and integration reloads. Each slide has separate open and close padding controls (0 to 5 seconds in half-second steps). Padding defaults to zero. No bridge update is required.

The existing Open Seconds and Close Seconds settings represent typical travel time. If a setting already includes extra hold time, subtract that allowance before adding it as padding. For example, 30 seconds of travel plus 2 seconds of padding keeps a 32-second full extension. A halfway move from closed takes 15 seconds.

Padding applies only to commands targeting a fully extended or retracted slide, up to 90 seconds total. Partial moves, jogs and position estimates exclude padding. A request at an already estimated endpoint does not start another hold. Supervise all movement and observe equipment limits. Timing cannot confirm physical travel. Check the initial estimate after upgrading and use the matching reset button at a known endpoint.
