from custom_components.precision_plex.travel_model import (
    initial,
    begin,
    progress,
    finish,
    invalidate,
)


def run(d, key, t, held=True, risk=0):
    begin(d, key, 0)
    progress(d, t / 2, risk)
    progress(d, t, 0)
    finish(d, held, "test")


for name, ext, ret in [
    ("bedroom", 26.36, 22.54),
    ("sofa", 30, 28),
    ("wardrobe", 18, 17),
]:
    d = initial(name, ext, ret)
    run(d, "extend", ext, False)
    assert d["position"] == 99 and not d["extend_runs"]
    d = initial(name, ext, ret)
    run(d, "extend", ext)
    assert d["endpoint"] == 100 and not d["extend_runs"]
    run(d, "retract", ret)
    assert d["endpoint"] == 0 and d["retract_runs"] == [ret]
    run(d, "extend", ext)
    run(d, "retract", ret + 1)
    assert d["retract"] == ret + 0.25
    run(d, "extend", ext, True, 1)
    assert d["position"] == 99 and d["endpoint"] is None and d["extend_count"] == 1
    invalidate(d, "Lost")
    assert d["confidence"] == "Low" and d["cumulative"] == 0
d = initial("bedroom", 29, 26)
run(d, "extend", 10, False)
run(d, "extend", 10, False)
assert d["cumulative"] == 20 and abs(d["position"] - 75.87) < 0.02
run(d, "retract", 5, False)
assert (
    abs(d["position"] - ((20 / 26.36 - 5 / 22.54) * 100)) < 0.02
    and d["cumulative"] == 5
)
run(d, "extend", 12.21)
assert d["position"] == 100 and d["extend_count"] == 0
run(d, "retract", 8)
assert d["endpoint"] is None and d["retract_count"] == 0
print("All three model replays passed")
