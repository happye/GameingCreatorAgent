import runpy
from pathlib import Path

import numpy as np

base = Path(__file__).parents[1] / "scripts"
cross = runpy.run_path(str(base / "check-shot-cross-source.py"))
axis = runpy.run_path(str(base / "score-shot-cross-source.py"))


def test_find_exact_excerpt_amid_unrelated_frames():
    rng = np.random.default_rng(47)
    src = rng.integers(0, 255, (60, 9, 16, 1), dtype=np.uint8)
    a = np.repeat(np.repeat(np.repeat(src, 12, axis=1), 12, axis=2), 3, axis=3)
    b = a[14:46].copy()
    assert cross["scan"](a, b) == [dict(a=14, b=0, n=32, mae=0)]
    assert cross["scan"](b, a) == [dict(a=0, b=14, n=32, mae=0)]
    assert not cross["scan"](a, b[:11])


def test_visual_axis_keeps_source_id_and_clock_unchanged():
    def row(name, start, offset):
        clip = dict(sourceSha256=name, startUs=start, endUs=start + 2000000)
        return dict(offset=offset, frames=60, B=dict(pick=dict(clip=clip)))

    lines = [row("a", 3000000, 0), row("b", 500000, 60)]
    x = axis["score"](lines, dict(a=0, b=3000000))
    assert x["metrics"]["all"] == 1500000
    assert x["pairs"] == [dict(i=1, j=2, start=3500000, end=5000000, cross=True)]
    assert lines == [row("a", 3000000, 0), row("b", 500000, 60)]
