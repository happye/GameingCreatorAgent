import runpy
from pathlib import Path

s = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "retime-shot-award.py"))


def test_balances_the_shorter_reading_within_one_second():
    t = dict(n=60, names=list(range(6, 23)), numbers=list(range(29, 51)))
    x = s["choose"](t)
    assert x["shift"] == -4
    assert x["estimated"]["counts"] == [12, 12]
    assert x["estimated"]["run"] == [12, 12]


def test_does_not_join_reversed_or_missing_readings():
    assert s["choose"](dict(n=60, names=[22], numbers=[9])) is None
    assert s["choose"](dict(n=60, names=[0], numbers=[30])) is None
    assert s["choose"](dict(n=60, names=[], numbers=[2])) is None
    assert s["longest"]([1, 2, 4, 5, 6, 9]) == 3
