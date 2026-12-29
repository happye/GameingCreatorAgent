import runpy
from pathlib import Path

a = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/compare-shot-allocation.py"))


def hit(start, end, rank=1, source="a"):
    return dict(rank=rank, clip=dict(sourceSha256=source, startUs=start, endUs=end))


def test_union_counts_nested_and_triply_repeated_seconds_only_once():
    assert a["allocated"]([hit(0, 10), hit(1, 4), hit(2, 14), hit(4, 8, source="b"), None]) == 18


def test_scarce_row_can_reserve_its_only_viable_window():
    pool = [[hit(0, 5), hit(6, 11, 2)], [hit(0, 5)], []]
    assert a["arrange"](pool, strict=True) == [hit(0, 5), None, None]
    assert a["arrange"](pool, scarce=True, strict=True) == [hit(6, 11, 2), hit(0, 5), None]


def test_protection_does_not_trade_away_rank_for_less_reuse():
    pool = [[hit(0, 5)], [hit(1, 6), hit(7, 12, 2)]]
    baseline = [row[0] for row in pool]
    assert a["protect"](pool, baseline) == baseline
    assert a["protect"]([[hit(8, 13), hit(0, 5, 2)], [hit(0, 5)]], [hit(0, 5, 2), hit(0, 5)]) == [
        hit(8, 13),
        hit(0, 5),
    ]
