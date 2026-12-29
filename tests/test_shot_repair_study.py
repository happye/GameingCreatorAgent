import runpy
from pathlib import Path

import pytest

s = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/protect-shot-result.py"))
repair = s["s"]


def test_trim_does_not_change_total_time_or_source_selection():
    rows = [dict(offset=i * 30, count=30, start=i, run="src") for i in range(4)]
    changed = repair["trim"](rows, 50)
    assert [x["count"] for x in changed] == [30, 20, 40, 30]
    assert rows[2]["offset"] == 60
    assert repair["overlap"](changed)
    fixed = s["protect"](rows, changed, 2.5)
    assert fixed[2]["stretch"] == [0.5, 1]
    assert "stretch" not in changed[2]
    with pytest.raises(ValueError):
        s["protect"](rows, changed, 3.1)
    with pytest.raises(ValueError):
        repair["trim"](rows, 30)


def test_pause_when_replacement_overlaps_locked_neighbour():
    hit = dict(run="src", start=1, count=30, offset=0)
    assert repair["overlap"]([hit, dict(hit, start=1.75)])
    assert not repair["overlap"]([hit, dict(hit, start=2)])
    assert not repair["overlap"]([hit, dict(hit, run="other")])
    assert repair["signed_distance"]([hit], "src", 2, 1) is None
