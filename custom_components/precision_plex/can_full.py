"""One full-travel request, tied to one new receiver cycle. No actuator access."""

import asyncio
from time import monotonic
from homeassistant.exceptions import HomeAssistantError

LIMITS = {"sofa_slide": 45, "bedroom_slide": 45, "wardrobe_slide": 30}


class DriveGuard:
    def __init__(self, hass, key, extend):
        self.hass = hass
        self.limit = LIMITS[key]
        self.slide = key.removesuffix("_slide")
        self.prefix = f"sensor.precision_plex_lin_receiver_{self.slide}_can_"
        self.direction = 3 if extend else 2
        self.endpoint = 100 if extend else 0
        self.seen = None
        self.elapsed = -1
        self.stopped = False
        self.started = None
        self.baseline = None

    def sample(self):
        value = self.hass.states.get

        def read(suffix):
            state = value(self.prefix + suffix)
            return state.state if state else ""

        if (
            read("faults") not in ("None", "Stored only")
            or read("output_latch") != "Clear"
        ):
            raise HomeAssistantError("CAN fault, latch or unavailable diagnostics")
        try:
            phase, seq, direction, began, elapsed, risks = read("travel").split()
            seq, direction, began, elapsed, risks = map(
                int, (seq, direction, began, elapsed, risks)
            )
        except ValueError as exc:
            raise HomeAssistantError("Missing CAN cycle") from exc
        if phase not in ("idle", "run", "wait", "done") or (phase != "idle" and risks):
            raise HomeAssistantError("Unsafe CAN cycle")
        return phase, seq, direction, began, elapsed

    def arm(self):
        phase, seq, direction, began, elapsed = self.sample()
        drive = self.hass.states.get(self.prefix + "drive")
        if phase not in ("idle", "done") or not drive or drive.state != "Stopped":
            raise HomeAssistantError("Slide not idle")
        self.baseline = (phase, seq, direction, began, elapsed)
        self.started = monotonic()

    def poll(self):
        if self.stopped:
            return "can_end"
        now = monotonic()
        sample = self.sample()
        phase, seq, direction, began, elapsed = sample
        if now - self.started >= self.limit:
            raise HomeAssistantError("CAN emergency runtime limit")
        if not self.seen:
            if now - self.started >= 2.5:
                raise HomeAssistantError("No fresh CAN drive within startup window")
            if sample == self.baseline:
                return "can_wait"
            if (
                phase != "run"
                or seq != self.baseline[1] + 1
                or direction != self.direction
                or elapsed > 1000
            ):
                raise HomeAssistantError("Unexpected CAN start")
            self.seen = (seq, direction, began)
        if (seq, direction, began) != self.seen or elapsed < self.elapsed:
            raise HomeAssistantError("CAN direction or cycle changed")
        if phase in ("wait", "done"):
            self.stopped = True
            return "can_end"
        if phase != "run":
            raise HomeAssistantError("Unknown CAN drive")
        if elapsed == self.elapsed:
            if now - self.progress >= 0.65:
                raise HomeAssistantError("CAN progress stale")
            return None
        self.elapsed = elapsed
        self.progress = now
        return "can_drive"

    async def inferred(self, stop):
        # Release has already been sent. Do not drive while checking the endpoint.
        deadline = monotonic() + 3.2
        while not stop.is_set() and monotonic() < deadline:
            phase, seq, direction, began, _ = self.sample()
            if (seq, direction, began) != self.seen or phase not in ("wait", "done"):
                return False
            if phase == "done":
                obs = self.hass.states.get(
                    f"sensor.precision_plex_{self.slide}_travel_observer"
                )
                raw = self.hass.states.get(self.prefix + "travel")
                if (
                    obs
                    and obs.state == "Stopped"
                    and obs.last_updated >= raw.last_changed
                ):
                    return obs.attributes.get(
                        "endpoint"
                    ) == self.endpoint and not obs.attributes.get("risks")
            try:
                await asyncio.wait_for(stop.wait(), 0.1)
            except asyncio.TimeoutError:
                pass
        return False
