import runpy
from pathlib import Path

import pytest

z = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/compare-shot-zoom.py"))


def test_reward_and_conflicting_corner():
    c = z["CASES"]["strong"]
    assert z["box"](c)[0] == -59
    safe = z["protect"](c, [z["REWARD"]])
    assert safe == (20, 44, 1120, 630)
    assert z["box"](safe)[0] == 9
    assert z["protect"](c, [z["REWARD"], (1200, 100, 1260, 210)]) == z["CASES"]["plain"]
    assert z["protect"](c, [(810, 90, 900, 210)]) == c


def test_anchor_requires_unique_coverage():
    find = z["s"]["anchor"]
    seg = dict(start=4, count=90, offset=150, run="60c")
    assert find([seg], 5) == 180
    for layout, t in (([seg], 7), ([seg, seg], 5)):
        with pytest.raises(ValueError):
            find(layout, t)
