import runpy
from pathlib import Path

v = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/compare-shot-sampling.py"))


def test_cut_and_motion_respect_budget_gap_and_source_clock():
    scores = {t: 1.0 for t in range(0, 3000000, 50000)}
    scores[400000] = 99.0
    base = list(range(0, 3000000, 500000))
    for mode in ("cut", "motion", "cutGuard", "motionGuard", "missingGuard", "fixed"):
        for extra in (0, 1):
            ts = v["allocate"](base, scores, [399999], 3000000, mode, extra)
            assert len(ts) == len(set(ts)) == len(base) + extra
            assert set(ts) <= scores.keys()
            result = v["measure"](ts, 3000000, [399999])
            assert result["maxGap"] <= 750000
            if mode.endswith("Guard"):
                assert result["ordinary"] == [6, 6]
            if mode in ("cut", "motion"):
                assert 400000 in ts


def test_half_open_short_intervals():
    assert v["measure"]([0, 500000], 1000000, [200000, 500000])["short"] == [2, 3]


def test_missing_guard_only_moves_into_uncovered_shot():
    scores = {t: 0.0 for t in range(0, 1500000, 50000)}
    ts = v["allocate"]([0, 500000, 1000000], scores, [100000, 200000], 1500000, "missingGuard")
    assert ts == [150000, 500000, 1000000]
