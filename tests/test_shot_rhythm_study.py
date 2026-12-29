import runpy
from pathlib import Path

r = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/compare-shot-rhythm.py"))


def test_onsets_stay_put_when_nearby_cuts_move():
    rows = [dict(run="a", offset=i * 60, count=60, start=5 + i * 5) for i in range(4)]
    changed = r["constrained"](rows, [57, 125, 184])
    assert [s["offset"] for s in changed] == [0, 57, 120, 184]
    assert sum(s["count"] for s in changed) == 240
    for orig, row in zip(rows, changed, strict=True):
        assert (
            round(orig["start"] * 30) - orig["offset"] == round(row["start"] * 30) - row["offset"]
        )
    assert rows[1]["offset"] == 60


def test_snap_proposal_keeps_exact_input_frame_count():
    rows = [
        dict(run="a", offset=0, count=98, start=1.0),
        dict(run="b", offset=98, count=94, start=1.0),
    ]
    result = r["proposal"](rows, dict(beatsUs=[3000000, 6000000], durationUs=8000000), 700)
    assert result["beforeSeconds"] == 192 / 30 and result["afterSeconds"] < 192 / 30
