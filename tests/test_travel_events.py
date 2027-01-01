"""Replay firmware and LIN state changes without touching HA or the bus."""

import ast
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from pathlib import Path
from custom_components.precision_plex import travel_model as model


def utcnow():
    return datetime.now(timezone.utc)


class SensorEntity:
    def async_write_ha_state(self):
        pass


class RestoreEntity:
    pass


def callback(f):
    return f


module = ast.parse(
    (
        Path(__file__).resolve().parents[1]
        / "custom_components/precision_plex/travel.py"
    ).read_text()
)
module.body = [node for node in module.body if isinstance(node, ast.ClassDef)]
exec(compile(module, "travel.py", "exec"))


class States(dict):
    def is_state(self, key, value):
        return key in self and self[key].state == value


for key, duration in [("bedroom", 26360), ("sofa", 30000), ("wardrobe", 18000)]:
    obs = TravelObserver(NS(entry_id="test"), key, duration / 1000, 17)
    states = States()
    obs.hass = NS(states=states)
    states[obs.cover] = NS(attributes={"current_position": 0})

    def send(e, v):
        states[e] = NS(entity_id=e, state=v, last_changed=utcnow())
        obs._changed(NS(data={"entity_id": e, "new_state": states[e]}))

    def can(s):
        send(obs.source, s)

    can("idle 0 0 0 0 0")
    send(obs.lin + "out", "on")
    can("run 1 3 900 75 0")
    can("run 1 3 900 10000 0")
    assert obs.data["seconds"] == 10
    can(f"wait 1 3 900 {duration} 0")
    send(obs.lin + "out", "off")
    can(f"done 1 3 900 {duration} 0")
    assert obs.data["endpoint"] == 100 and obs.data["release_delta"] >= 0
    send(obs.lin + "in", "on")
    can("run 2 2 40000 65 0")
    can("run 2 2 40000 10000 0")
    send(obs.lin + "in", "off")
    can("wait 2 2 40000 10500 0")
    can("done 2 2 40000 10500 0")
    assert obs.data["reason"] == "Request released before stop"
    send(obs.lin + "in", "on")
    can("run 3 2 60000 122 0")
    can("wait 3 2 60000 6000 0")
    can("done 3 2 60000 6000 1")
    assert obs.data["reason"] == "Check CAN flags" and obs.data["retract_count"] == 0
    can("unavailable")
    assert obs.native_value == "Waiting for CAN"
    can("done 3 2 60000 6000 1")
    assert obs.data["cycles"] == 3
    print(key, "event replay passed")
