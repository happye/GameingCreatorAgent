import runpy
from itertools import combinations, product
from pathlib import Path

s = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "preserve-shot-coverage.py"))


def item(edges):
    return dict(
        times=list(range(0, 1500000, 100000)),
        identity=dict(duration=1500000),
        base=[0, 500000, 1000000],
        edges=edges,
    )


def test_optimum_against_exhaustive():
    for extra in combinations(range(100000, 1500000, 100000), 3):
        d = item(list(extra))
        choices = product(*[range(t, t + 200001, 100000) for t in d["base"]])
        observations = [s["m"]["report"](d, list(x)) for x in choices]
        best = max(x["short"][0] for x in observations if not x["lost"] and not x["longLost"])
        r = s["m"]["report"](d, s["optimize"](d))
        assert not r["lost"] and not r["longLost"] and r["short"][0] == best


def test_previous_frame_can_cover_the_vacated_shot():
    d = item([600000, 1100000, 1300000])
    r = s["optimize"](d)
    assert 600000 <= r[1] < 1100000 <= r[2] < 1300000


def test_empty_clock_prefix_never_creates_frames():
    d = item([50000, 250000])
    d["times"].remove(0)
    d["base"][0] = 100000
    assert s["fill"](d, d["base"]) == d["base"]


def test_only_add_needed_frame():
    d = item([300000, 400000])
    assert s["fill"](d, d["base"]) == [0, 300000, 500000, 1000000]
