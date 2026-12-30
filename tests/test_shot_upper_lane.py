import runpy
from pathlib import Path

choose = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "test-upper-shot-lane.py"))[
    "choose"
]


def test_requires_obstruction_on_every_lower_lane():
    assert choose([[13, 0, 30, 0], [49, 0, 3, 0]], 1) == 1
    assert choose([[13, 0, 30, 0], [49, 12, 3, 0]], 1) == 7


def test_no_move_when_upper_also_obscures():
    assert choose([[13, 15, 30, 12]], 0) == 0


def test_no_evidence_stays_put():
    assert choose([], 1) == 1
