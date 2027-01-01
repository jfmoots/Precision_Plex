"""Passive drive-time model. No control interface."""

from statistics import median


def initial(name, extend, retract):
    return {
        "position": None,
        "confidence": "Unknown",
        "reason": "Waiting for drive",
        "direction": "",
        "seconds": 0,
        "cumulative": 0,
        "cycles": 0,
        "risks": 0,
        "phase": "Idle",
        "endpoint": None,
        "history": [],
        "last_stop": None,
        "last_start": None,
        "release_delta": None,
        "request_seen": False,
        "extend": 26.36 if name == "bedroom" else extend,
        "retract": 22.54 if name == "bedroom" else retract,
        "extend_runs": [],
        "retract_runs": [],
        "extend_count": 0,
        "retract_count": 0,
    }


def invalidate(d, reason):
    d.update(
        confidence="Low",
        endpoint=None,
        reason=reason,
        phase="Interrupted",
        cumulative=0,
    )


def begin(d, direction, position):
    if d["position"] is None and position is not None:
        d.update(position=position, confidence="Estimated")
    if d["direction"] != direction or d["endpoint"] is not None:
        d["cumulative"] = 0
    d.update(
        direction=direction,
        phase="Driving",
        seconds=0,
        risks=0,
        reason="Observing",
        cycles=d["cycles"] + 1,
        start=d["position"],
        prior=d["endpoint"],
        endpoint=None,
        offset=d["cumulative"],
    )
    if d["confidence"] == "Inferred endpoint":
        d["confidence"] = "Estimated"


def progress(d, seconds, risks):
    direction = d["direction"]
    d.update(
        seconds=seconds,
        cumulative=round(d["offset"] + seconds, 3),
        risks=d["risks"] | risks,
    )
    if d["start"] is not None:
        change = 100 * seconds / d[direction]
        pos = d["start"] + (change if direction == "extend" else -change)
        d["position"] = round(min(99, max(1, pos)), 2)


def finish(d, held, timestamp):
    key = d["direction"]
    target = 100 if key == "extend" else 0
    runs = d[key + "_runs"]
    ref = d[key]
    duration = d["seconds"]
    # Only a continuous run from the opposite inferred stop can calibrate.
    full = d["prior"] == 100 - target
    tolerance = 0.09 if runs or d.get("seeded") else 0.18
    near = abs(duration / ref - 1) <= tolerance
    plausible = d["cumulative"] >= ref * (1 - tolerance) or (
        d["confidence"] == "Estimated"
        and d["start"] is not None
        and abs(target - d["start"]) >= 10
        and abs(target - d["start"]) <= duration / ref * 100 + 3
    )
    reason = "Partial / early stop"
    if d["risks"]:
        reason = "Check CAN flags"
        d.update(confidence="Low", cumulative=0)
    elif not held:
        reason = (
            "Request released before stop" if held is False else "Request unverified"
        )
    elif plausible and (not full or near):
        d.update(position=target, endpoint=target, confidence="Inferred endpoint")
        reason = "Likely endpoint"
        if full and near:
            if len(runs) >= 3 and abs(duration / median(runs) - 1) > 0.1:
                reason = "Timing outlier"
            else:
                d[key] = round(0.75 * ref + 0.25 * duration, 3) if runs else duration
                d[key + "_runs"] = (runs + [duration])[-12:]
                d[key + "_count"] += 1
                reason = "Full run learned"
    elif full and not near:
        reason = "Outside timing window"
        d["confidence"] = "Low"
    d.update(reason=reason, phase="Stopped", last_stop=timestamp)
    d["history"] = (
        d["history"]
        + [
            {
                "at": timestamp,
                "direction": key,
                "seconds": duration,
                "release_delta": d["release_delta"],
                "held": held,
                "risks": d["risks"],
                "result": reason,
            }
        ]
    )[-12:]
