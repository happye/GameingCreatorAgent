import runpy
from pathlib import Path

s = runpy.run_path(str(Path(__file__).parents[1] / "scripts/compare-shot-counter-pool.py"))


def test_concentration_cost_is_explicit():
    counts = [1, 1, 1, 3]
    visible = [range(k) for k in (10, 15, 8, 40)]
    assert s["redistribute"](visible, counts, 0, "cycle") == [2, 1, 0, 3]
    assert s["redistribute"](visible, counts, 0, "span") == [1, 2, 0, 3]
    assert s["redistribute"](visible, counts, 0, "borrow") == [2, 2, 0, 2]
    assert counts == [1, 1, 1, 3]


def test_priority_only_changes_tie():
    def choose(mode):
        windows = [
            dict(visible={i: 0.93 for i in range(k)}, added=0, seen={0: dict(name=True)})
            for k in (9, 12)
        ]
        return s["s"]["allocate"](windows, mode, 1, lambda j, i: dict(name=True))

    assert choose("target") == [(0, 8)]
    assert choose("span") == [(1, 11)]
