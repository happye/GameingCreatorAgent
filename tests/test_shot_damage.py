import runpy
from pathlib import Path

import numpy as np

scripts = Path(__file__).parents[1] / "scripts"
find = runpy.run_path(str(scripts / "find-shot-damage.py"))
read = runpy.run_path(str(scripts / "read-shot-located-damage.py"))
bind = runpy.run_path(str(scripts / "bind-shot-damage.py"))["bind"]


def test_full_frame_search_matches_direct_normalized_correlation():
    rng = np.random.default_rng(10)
    for size in [(18, 34), (19, 35)]:
        img = rng.normal(size=size)
        t = rng.normal(size=(4, 7))
        w = np.lib.stride_tricks.sliding_window_view(img, t.shape)
        p = w - w.mean((2, 3), keepdims=True)
        expected = (p * (t - t.mean())).sum((2, 3)) / (
            np.linalg.norm(p, axis=(2, 3)) * np.linalg.norm(t - t.mean())
        )
        x, y, value = find["match"](img, t.shape, find["prepare"](t, size))
        assert (y, x) == np.unravel_index(expected.argmax(), expected.shape)
        assert abs(value - expected.max()) < 1e-7


def test_last_possible_position_and_uniform_empty_frame():
    t = np.arange(28).reshape(4, 7) ** 2
    img = np.full((27, 36), 10.0)
    kernel = find["prepare"](t, img.shape)
    assert abs(find["match"](img, t.shape, kernel)[2]) < 1e-7
    img[-4:, -7:] = t * 2 + 120
    assert find["match"](img, t.shape, kernel)[:2] == (29, 23)


def test_missing_frames_and_cuts_stop_label_borrowing():
    r = {
        i: dict(us=i * 100000, strict=123 if i != 1 else None, label="DAMAGE" if i == 1 else "")
        for i in [0, 1, 2, 3, 5]
    }
    assert bind(r, [], 100000) == {0: 1, 2: 1}
    assert bind(r, [200000], 1000000) == {0: 1}
    assert bind(r, [], 1000000) == {0: 1, 2: 1, 3: 1}


def test_disagreement_including_truncated_digits_abstains():
    def pick(*values):
        return read["m"]["parse"]({"data": {i: dict(text=v) for i, v in enumerate(values)}}, 2)

    assert pick("4229", "229", "4229", "229") is None
    assert pick("3966", "3966", "3956", "") is None
    assert pick("970", "970", "", "") == 970
    assert pick("970", "", "", "") is None
