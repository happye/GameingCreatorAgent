import runpy
from pathlib import Path

import av
import numpy as np

s = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "score-shot-subtitle-space.py"))


def series(costs):
    return [
        dict(role="check" if i % 2 else "plan", hits=c if not i % 2 else [0, 0, 0])
        for c in costs
        for i in range(5)
    ]


def test_held_out_never_changes_decision():
    rows = series([[80, 0, 0], [0, 70, 20]])
    assert s["choose"](rows, 2, 0) == [1, 0]
    for r in rows:
        if r["role"] == "check":
            r["hits"] = [0, 10000, 20000]
    assert s["choose"](rows, 2, 0) == [1, 0]


def test_no_jump_in_unobserved_gap():
    rows = series([[80, 0, 0], [0, 0, 0], [60, 0, 0]])
    assert s["choose"](rows, 3, 0) == [1, 0, 1]
    assert s["choose"](rows, 3, 600) == [1, 1, 1]


def test_overlapping_words_are_a_union():
    image = np.full((540, 960), 125, np.uint8)
    image[100:120, 10:40] = 200
    f = av.VideoFrame.from_ndarray(image, format="gray")
    assert s["overlap"](f, [(10, 100, 30, 120), (15, 100, 40, 120)]) == 600
    assert s["overlap"](f, [(40, 100, 80, 120)]) == 0


def test_ignore_punctuation_only():
    assert not s["boxes"](
        {
            "readings": {
                "zh-Hans-CN": [
                    dict(text="！！", words=[dict(text="！", height=15, width=12, x=1, y=30)])
                ]
            }
        }
    )
