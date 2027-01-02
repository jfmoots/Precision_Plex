"""Read-only Precision Plex travel observations, independent of cover control."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util.dt import utcnow

from . import travel_model as model


class TravelObserver(SensorEntity, RestoreEntity):
    _attr_should_poll = False
    _attr_icon = "mdi:chart-timeline-variant"

    def __init__(self, entry, slide, extend, retract):
        self._attr_unique_id = f"{entry.entry_id}_{slide}_travel_observer"
        self._attr_name = f"Precision Plex {slide.title()} Travel Observer"
        self.source = f"sensor.precision_plex_lin_receiver_{slide}_can_travel"
        self.cover = f"cover.basement_precision_plex_{slide}_slide"
        lin = "bed" if slide == "bedroom" else slide
        self.lin = f"binary_sensor.basement_precision_plex_{lin}_slide_"
        self.data = model.initial(slide, extend, retract)
        self.data["seeded"] = slide == "bedroom"
        self.token = None
        self.held = None
        self.online = False
        self.last = None
        self.release = self.stop = self.command = None

    @property
    def native_value(self):
        return self.data["phase"] if self.online else "Waiting for CAN"

    @property
    def extra_state_attributes(self):
        return dict(self.data, observation_only=False, source=self.source)

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        previous = await self.async_get_last_state()
        if previous:
            for key in self.data:
                if key in previous.attributes:
                    self.data[key] = previous.attributes[key]
            if self.data["cycles"]:
                model.invalidate(self.data, "Restored estimate • verify continuity")
        self.async_on_remove(
            async_track_state_change_event(
                self.hass,
                [self.source, self.lin + "in", self.lin + "out"],
                self._changed,
            )
        )
        self._read(self.hass.states.get(self.source))

    @callback
    def _changed(self, event):
        state = event.data.get("new_state")
        if event.data["entity_id"] == self.source:
            self._read(state)
        elif state and state.entity_id == self.command and self.online:
            if state.state == "on" and self.data["phase"] == "Driving":
                self.data["request_seen"] = True
                self.release = None
            elif (
                state.state == "off"
                and self.data["request_seen"]
                and self.release is None
            ):
                self.release = state.last_changed
                if self.stop:
                    self.data["release_delta"] = round(
                        (self.release - self.stop).total_seconds(), 3
                    )
                    if self.data["phase"] == "Stopped" and self.data["history"]:
                        self.data["history"] = [
                            *self.data["history"][:-1],
                            dict(
                                self.data["history"][-1],
                                release_delta=self.data["release_delta"],
                            ),
                        ]
            else:
                return
        else:
            return
        self.async_write_ha_state()

    def _read(self, state):
        d = self.data
        try:
            phase, seq, direction, began, ms, flags = state.state.split()
            token = (int(seq), int(began))
            elapsed, risks = int(ms) / 1000, int(flags)
            if phase not in ("idle", "run", "wait", "done") or (
                phase != "idle" and direction not in ("2", "3")
            ):
                raise ValueError
        except (AttributeError, ValueError):
            if self.online:
                model.invalidate(d, "CAN or cycle gap")
            self.online = False
            self.token = None
            return
        ready = self.online
        self.online = True
        if phase == "idle":
            if self.token or self.last:
                model.invalidate(d, "Receiver restarted")
            self.token = self.last = None
            return
        if phase == "run" and token != self.token:
            if self.token and d["phase"] == "Checking stop":
                # A fast restart supersedes the post-stop fault check.
                # Keep the drive time but never train on this short pause.
                model.finish(d, None, self.stop.isoformat(timespec="seconds"))
                self.last, self.token = self.token, None
            if (
                self.token
                or not ready
                or elapsed > 1
                or (self.last and token[0] != self.last[0] + 1)
            ):
                model.invalidate(d, "Missed transition")
                risks |= 8
            cover = self.hass.states.get(self.cover)
            position = cover.attributes.get("current_position") if cover else None
            model.begin(d, "extend" if direction == "3" else "retract", position)
            self.command = self.lin + ("out" if direction == "3" else "in")
            self.release = self.stop = None
            d.update(
                last_start=utcnow().isoformat(timespec="seconds"),
                release_delta=None,
                request_seen=self.hass.states.is_state(self.command, "on"),
            )
            self.token = token
            self.held = None
        if token != self.token:
            if self.last != token and ready:
                model.invalidate(d, "Incomplete observation")
            self.last = token
            return
        model.progress(d, elapsed, risks)
        if phase == "run":
            return
        if d["phase"] == "Driving":
            self.stop = utcnow()
            if self.release:
                d["release_delta"] = round(
                    (self.release - self.stop).total_seconds(), 3
                )
            command = self.hass.states.get(self.command)
            if command and command.state in ("on", "off"):
                self.held = (command.state == "on") if d["request_seen"] else None
            else:
                self.held = None
                d["risks"] |= 8
            d["phase"] = "Checking stop"
        if phase == "done":
            model.finish(d, self.held, self.stop.isoformat(timespec="seconds"))
            self.last, self.token = token, None
