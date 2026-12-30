import runpy
from pathlib import Path

import numpy as np
import pytest

fuse = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "compare-shot-temporal-text.py"))[
    "fuse"
]


def sample(n):
    return dict(video="a", line=1, frame=n, x=5, y=10), np.array(
        [[180, 210], [220, 240]], dtype=np.uint8
    ) + n


@pytest.mark.parametrize(
    "change", [dict(video="b"), dict(line=2), dict(frame=4), dict(x=8), dict(y=13)]
)
def test_no_crossing(change):
    g = [sample(i) for i in range(3)]
    g[1][0].update(change)
    image, count = fuse(g, 0)
    assert count == 1
    np.testing.assert_array_equal(image, g[0][1])


def test_changed_texture_blocks_next_frame():
    g = [sample(i) for i in range(3)]
    g[1] = (g[1][0], 255 - g[1][1])
    assert fuse(g, 0)[1] == 1


def test_center_and_edges():
    g = [sample(i) for i in range(7)]
    for i, n, expected in [(0, 3, 1), (3, 5, 3), (6, 3, 5)]:
        image, count = fuse(g, i)
        assert count == n and image.dtype == np.uint8
        np.testing.assert_array_equal(image, g[expected][1])
