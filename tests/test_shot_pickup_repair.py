import runpy
from pathlib import Path

import numpy as np
import pytest

r = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/repair-shot-pickups.py"))
t = r["tools"]


def test_search_moving_icon_across_full_frame_and_handle_constant_background():
    im = np.full((130, 210), 40, dtype=np.float32)
    seed = np.random.default_rng(1).uniform(0, 255, (13, 13)).astype(np.float32)
    im[33:46, 131:144] = seed
    match = t["hud"]["locate"](im, seed)
    assert match == dict(x=137, y=39, score=1)
    assert t["hud"]["locate"](im * 0, seed)["score"] == 0
    with pytest.raises(ValueError):
        t["hud"]["locate"](im, seed * 0)


def test_exclusive_cut_end_and_source_isolation():
    line = dict(
        line=7, offset=50, frames=30, clip=dict(sourceSha256="a", startUs=500000, endUs=1500000)
    )
    times = [dict(us=t) for t in (499999, 500000, 1499999, 1500000)]
    assert t["mapping"]([line], "a", times) == {50: (7, 1), 79: (7, 2)}
    assert not t["mapping"]([line], "b", times)


def test_adjust_keeps_margin_or_returns_no_solution():
    event = dict(start=700000, end=2200000)
    assert r["adjust"](0, 60, event, 4000000) == 400000
    assert r["adjust"](620000, 60, event, 4000000) == 500000
    assert r["adjust"](0, 50, event, 4000000) is None
    assert r["adjust"](0, 60, event, 2200000) is None


def test_do_not_link_across_cuts_or_infer_missing_side():
    times = [dict(us=i * 500000) for i in range(4)]
    a = dict(index=0, line=1, video="v", score=0.97, name=True, left=None, right=None)
    b = dict(a, index=1, name=False, left="64", right="65")
    assert len(r["bursts"]([a, b], times)) == 1
    for bad in (
        dict(b, index=2),
        dict(b, line=2),
        dict(b, video="w"),
        dict(b, right=None),
        dict(b, right="63"),
        dict(b, score=0.5),
    ):
        assert not r["bursts"]([a, bad], times)
    assert not r["bursts"]([a, b, dict(b, index=2, left="65", right="66")], times)
