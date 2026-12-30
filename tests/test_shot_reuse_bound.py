import runpy
from itertools import combinations, product
from pathlib import Path

capacity = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "bound-shot-reuse.py"))[
    "capacity"
]


def test_needs_augmenting_path():
    q = {1: (1, [("a", 0, 2)]), 2: (1, [("a", 0, 1)])}
    assert capacity(q)["repeatLower"] == 0


def test_shared_source_cannot_count_twice():
    q = {1: (3, [("a", 0, 3), ("a", 0, 3)]), 2: (3, [("a", 1, 4)]), 3: (4, [("b", 0, 5)])}
    d = capacity(q)
    assert d["repeatLower"] == 2 and d["lines"] == [1, 2] and d["available"] == 4


def test_upper_bound_agrees_with_exhaustive_split_allocations():
    options = [{0, 1}, {0, 1, 2}, {1, 2}, {1, 2, 3}, {2, 3, 4}]
    for a, b, c in product(options, repeat=3):
        q = {i: (2, [("s", min(z), max(z) + 1)]) for i, z in enumerate([a, b, c], 1)}
        best = max(
            len(set(x + y + z)) for x, y, z in product(*(combinations(z, 2) for z in (a, b, c)))
        )
        assert capacity(q)["uniqueUpper"] == best


def test_empty_line_and_source():
    assert capacity({})["uniqueUpper"] == 0
    assert capacity({4: (8, [])})["repeatLower"] == 8
