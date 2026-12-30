import itertools
import runpy
from pathlib import Path

z = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "plan-shot-subtitle-ties.py"))


def test_equal_total_but_different_frames_not_a_tie():
    rows = [dict(hits=a, role="plan") for a in [[85, 0, 85], [0, 85, 0], [0, 0, 0]]] + [
        dict(hits=[0, 0, 900], role="check")
    ]
    assert z["peers"](rows, 0) == [0, 2]
    assert z["peers"](rows, 1) == [1]


def test_three_choices_can_bridge_switch_without_blocking_text():
    assert z["stable"]([[1], [0, 1, 2], [0, 1], [1]]) == [1, 1, 1, 1]


def test_min_moves_matches_enumeration():
    def cost(p):
        return sum(a != b for a, b in itertools.pairwise(p)), sum(p), list(p)

    for choices in itertools.product([[0], [0, 1], [1, 2], [2], [0, 1, 2]], repeat=3):
        assert cost(z["stable"](choices)) == min(map(cost, itertools.product(*choices)))
