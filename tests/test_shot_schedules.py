import runpy
from pathlib import Path

import pytest

s = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/score-shot-schedules.py"))


@pytest.mark.parametrize("method", ["edge", "inside", "change", "score"])
def test_equal_distinct_reads_without_ocr_inputs(method):
    pool = [(j, 0.92, 100 + j % 3) for j in range(30) if j not in (10, 11, 12)]
    for k in range(len(pool) + 1):
        picked = s["choose"](pool, k, method)
        assert picked == sorted(set(picked)) and len(picked) == k
        assert set(picked) <= {v[0] for v in pool}


def test_name_must_precede_both_counts_and_fall_in_window():
    name = dict(name=True, frame=5, left=None, right=None)
    result = dict(name=False, frame=50, left="64", right="65")
    pair = ("64", "65")
    assert s["outcome"]([name, result], pair) == "correct"
    assert s["outcome"]([result, name], pair) == "miss"
    assert s["outcome"]([name, dict(result, frame=51)], pair) == "miss"
    assert s["outcome"]([name, result], ("65", "66")) == "conflict"
    assert s["outcome"]([name, dict(result, left="63")], pair) == "miss"


def test_feedback_reads_only_budgeted_frames_and_is_blind_to_expected_answer():
    calls = []

    def read(i):
        calls.append(i)
        return dict(frame=i, name=i == 2, left=None, right=None)

    visible = [(j, 0.93, 170) for j in range(32)]
    chosen = s["feedback"](visible, 4, 2, 6, read)
    assert sorted(calls) == chosen and len(chosen) == 4
    assert calls[0] == 2 and calls[1] > 2


def test_conflicting_digits_reported_even_with_a_correct_pair():
    rows = [
        dict(frame=1, name=True, left=None, right=None),
        dict(frame=2, name=False, left="64", right="65"),
        dict(frame=3, name=False, left="64", right="63"),
    ]
    result = s["details"](rows, ("64", "65"))
    assert result["anyCorrect"] and result["state"] == "correct" and not result["clean"]
    rows[2].update(left="65", right="66")
    assert s["details"](rows, ("64", "65"))["state"] == "conflict"
