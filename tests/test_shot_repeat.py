import runpy
from pathlib import Path

r = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "retime-shot-repeats.py"))
stats = r["s"]["stats"]


def cut(a, b, start, source="x"):
    return dict(
        offset=start * 30,
        frames=(b - a) * 30,
        B=dict(pick=dict(clip=dict(startUs=a * 1000000, endUs=b * 1000000, sourceSha256=source))),
    )


def test_third_appearance_compares_to_latest_only():
    result = stats([cut(0, 5, 0), cut(1, 4, 12), cut(0, 5, 17)])
    assert result["totals"]["all"] == 8000000
    assert result["totals"]["10"] == 3000000
    assert result["totals"]["adjacent"] == 6000000
    assert result["totals"]["20"] == 8000000


def test_different_sources_and_touching_edges():
    assert not stats([cut(1, 3, 0), cut(1, 3, 2, "y"), cut(3, 4, 4)])["pairs"]


def test_missing_row_preserves_real_lag():
    r = stats([cut(0, 3, 0), dict(B=dict(pick=None)), cut(1, 3, 11)])
    assert r["totals"]["adjacent"] == 0
    assert r["totals"]["10"] == 2000000


def test_handle_preserves_part_of_event_that_was_visible():
    c = cut(1, 5, 0)["B"]["pick"]["clip"]
    assert list(r["shifts"](c, 0, 6000000, 7000000, 30)) == [0]
    changes = list(r["shifts"](c, 500000, 4500000, 7000000, 30))
    assert min(changes) == -500000 and max(changes) == 0


all_pairs = runpy.run_path(
    str(Path(__file__).parents[1] / "scripts" / "check-shot-draft-reuse.py")
)["all_pairs"]


def test_direct_overlap_keeps_the_full_pair_across_intervening_reuse():
    lines = [cut(0, 5, 0), cut(1, 4, 12), cut(0, 5, 17)]
    spans = list(all_pairs(lines, [[1, 3]]))
    assert [(x["prev"], x["now"], x["end"] - x["start"], x["hint"]) for x in spans] == [
        (1, 2, 3000000, False),
        (1, 3, 5000000, True),
        (2, 3, 3000000, False),
    ]
    assert stats(lines)["totals"]["all"] == 8000000


def test_direct_overlap_maps_exact_second_across_gap_and_ignores_other_sources():
    lines = [cut(1, 3, 0), dict(B=dict(pick=None)), cut(2, 4, 10), cut(1, 3, 13, "y")]
    (pair,) = all_pairs(lines, [])
    assert (pair["prev"], pair["now"]) == (1, 3)
    assert (pair["first"], pair["second"], pair["lag"]) == (30000000, 300000000, 270000000)
    lines[2]["B"]["pick"]["clip"]["startUs"] += 1
    assert list(all_pairs(lines, [])) == []
