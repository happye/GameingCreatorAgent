import runpy
from pathlib import Path

p = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "replay-shot-award-studio.py"))


def sample(i, *, name=False, score=1, before=None, after=None):
    return dict(index=i, us=500000 * i, name=name, score=score, left=before, right=after)


def test_shortest_complete_ordered_observation():
    rows = [sample(0, name=True), sample(1, name=True), sample(2, before="31", after="32")]
    assert list(p["pairs"](rows)) == [(1, 2, "31", "32")]


def test_no_crossing_discontinuity_conflict_or_missing_count():
    a = sample(0, name=True)
    b = sample(2, before="44", after="45")
    for rows in (
        [a, sample(1, score=0.89), b],
        [a, sample(1, before="45", after="46"), b],
        [a, sample(1, before="44")],
        [a, sample(4, before="44", after="45")],
    ):
        assert not list(p["pairs"](rows))
