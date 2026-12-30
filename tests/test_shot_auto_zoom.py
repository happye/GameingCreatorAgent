import runpy
from pathlib import Path

import av
import numpy as np

p = Path(__file__).parents[1] / "scripts"
z = runpy.run_path(str(p / "auto-shot-zoom.py"))
restore = runpy.run_path(str(p / "read-shot-zoom.py"))["restore"]


def test_merge_moving_overlay_and_hold_crop():
    rows = [dict(x=22, y=y, score=0.97) for y in (247, 204, 268)]
    c = z["decide"](rows)
    assert c == (10, 44, 1120, 630)
    for r in rows:
        x, y, a, b = z["region"](r)
        assert x >= c[0] + 8 and y >= c[1] + 8 and a <= c[0] + c[2] - 8 and b <= c[1] + c[3] - 8


def test_conflict_or_missing_is_plain():
    rows = [dict(x=x, y=260, score=0.94) for x in (22, 540)]
    assert z["decide"](rows) == z["decide"]([]) == (0, 0, 1280, 720)
    assert z["decide"]([dict(x=300, y=200, score=0.8)]) == (0, 0, 1280, 720)


def test_gaps_do_not_join_overlays():
    assert z["groups"]([dict(score=x) for x in [0.95, 0.94, 0.8, 0.91]]) == [[0, 1], [3]]


def test_cropped_out_pixels_never_restored():
    f = av.VideoFrame.from_ndarray(np.full((720, 1280), 180, dtype=np.uint8), format="gray")
    restored = restore(f, (80, 44, 1120, 630)).to_ndarray()
    assert not restored[:, :80].any() and not restored[:44].any()
    assert restored[44:, 80:1200].max() == 180
