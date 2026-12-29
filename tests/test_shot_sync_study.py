import runpy
from pathlib import Path

import numpy as np

scripts = Path(__file__).resolve().parents[1] / "scripts"
sync = runpy.run_path(str(scripts / "align-shot-words.py"))
ocr = runpy.run_path(str(scripts / "check-shot-readability.py"))


def test_waveform_lag_direction_and_correlation():
    ref = np.array([2.0, 1.0, -4.0, 3.0, 0.0])
    lag, corr = sync["correlate"](np.pad(ref, (5, 3)), ref)
    assert lag == 5 and corr > 0.999


def test_guard_preserves_full_action_with_same_voice_length():
    v = dict(start=0, end=115614, words={"鲈鱼": 1.765})
    a, b = [sync["layout"]("fish", v, arm)[0] for arm in ("align", "protect")]
    assert a["count"] == b["count"] == 158
    first, last = a["sourceEvent"]
    assert a["start"] > first and b["start"] <= first and b["start"] + 158 / 30 >= last


def test_reversing_scenes_does_not_reverse_source_time_or_audio():
    v = dict(start=0, end=115215, words={"园艺": 0.821, "烹饪": 2.204})
    rows = sync["layout"]("garden", v, "reverse")
    assert [r["term"] for r in rows] == ["烹饪", "园艺"]
    assert sum(r["count"] for r in rows) == 157
    assert rows[0]["offset"] == 0 and rows[1]["offset"] == rows[0]["count"]


def test_number_is_continuous_and_attached_to_object():
    assert ocr["longest"]([1, 2, 4, 5, 6, 8]) == 3
    assert ocr["longest"]([]) == 0
    assert ocr["matches"](["海 鲈 鱼 ＋ １"]) == (True, True)
    assert ocr["matches"](["海鲈鱼+10"]) == (True, False)
    assert ocr["matches"](["海鲈鱼", "+1"]) == (True, False)
