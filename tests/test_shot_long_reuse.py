import runpy
from itertools import combinations, product
from pathlib import Path
from random import Random

s = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "solve-shot-long-reuse.py"))


def test_solver_against_all_integer_starts():
    rng = Random(48)
    for _ in range(200):
        items = []
        for i in range(rng.randrange(1, 7)):
            a = rng.randrange(7)
            items.append(
                dict(
                    index=i,
                    source=rng.choice("aab"),
                    length=rng.randrange(1, 8),
                    free=[a, a + rng.randrange(4)],
                )
            )
        pairs = [
            (i, j)
            for i, j in combinations(range(len(items)), 2)
            if items[i]["source"] == items[j]["source"]
        ]
        best = min(
            max(
                (
                    len(
                        set(range(x[i], x[i] + items[i]["length"]))
                        & set(range(x[j], x[j] + items[j]["length"]))
                    )
                    for i, j in pairs
                ),
                default=0,
            )
            for x in product(*(range(t["free"][0], t["free"][1] + 1) for t in items))
        )
        assert s["solve"](items, "free")["minimum"] == best


def test_three_mutually_constrained_cuts_need_more_than_pairwise_bound():
    items = [dict(index=i, source="a", length=6, free=[0, 6]) for i in range(3)]
    assert s["b"]["smallest"]([0, 6], [0, 6], 6, 6) == 0
    assert s["solve"](items, "free")["minimum"] == 3


def test_retained_evidence_and_clock_limits():
    bounds = s["b"]["bounds"]
    assert bounds(dict(startUs=3, endUs=9), 2, 10, 12) == (3, 3)
    assert bounds(dict(startUs=3, endUs=9), 5, 6, 12) == (0, 5)
    assert bounds(dict(startUs=3, endUs=9), 6, 8, 10) == (2, 4)
