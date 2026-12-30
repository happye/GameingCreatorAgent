import runpy
from pathlib import Path

add = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "score-shot-black-intervals.py"))[
    "add_missing"
]


def test_never_use_black_or_prefix_frames():
    rows = [
        dict(kind=k, start=i * 200000, end=(i + 1) * 200000)
        for i, k in enumerate(["prefix", "black", "shot"])
    ]
    assert add(rows, [650000], [100000, 300000, 500000, 650000]) == ([500000, 650000], [500000])


def test_do_not_duplicate_covered_or_nearby_frames():
    row = dict(kind="shot", start=100000, end=200000)
    assert add([row], [170000], [125000, 170000])[1] == []
    assert add([row], [200000], [125000, 200000])[1] == []


def test_keep_minimum_spacing_and_choose_closest_to_center():
    row = dict(kind="shot", start=100000, end=400000)
    assert add([row], [0, 450000], [0, 100000, 200000, 240000, 390000, 450000])[1] == [240000]
