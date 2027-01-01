import runpy
from pathlib import Path

import numpy as np

s = runpy.run_path(str(Path(__file__).parents[1] / "scripts/probe-shot-counter-split.py"))


def test_split_tracks_change_not_midpoint():
    features = np.array([[1.0, 0]] * 3 + [[0.0, 1]] * 8)
    assert s["boundary"](features) == 3
    ids = [0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20]
    for k in range(12):
        selected = s["select"](ids, features, k, "split")
        assert (
            sorted(set(selected)) == selected and len(selected) == k and set(selected) <= set(ids)
        )
        if k >= 2:
            assert selected[0] <= 4 < selected[-1]


def test_static_frames_still_use_exact_budget():
    x = np.ones((3, 8))
    assert len(s["select"]([0, 2, 3], x, 2, "split")) == 2
    assert s["select"]([2], x[:1], 0, "split") == []
