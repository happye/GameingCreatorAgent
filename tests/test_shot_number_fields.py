import runpy
from pathlib import Path

s = runpy.run_path(str(Path(__file__).parents[1] / "scripts/score-shot-number-fields.py"))


def test_keep_conflicts_visible():
    row = dict(left="64", right=None)
    extra = dict(gray=dict(left=["63"], right=["65"]), white=dict(left=["64"], right=["66"]))
    assert s["decide"](row, extra, "fill") == row
    assert s["decide"](row, extra, "consensus") == dict(left=None, right=None)


def test_agreement_requires_both_reads():
    row = dict(left=None, right=None)
    extra = dict(gray=dict(left=["64"], right=["65"]), white=dict(left=["6 4"], right=["65"]))
    assert s["decide"](row, extra, "agree") == dict(left=None, right="65")
    assert s["parse"](["65", "66"]) is None


def test_phase_distinguishes_item_name_and_counter():
    row = dict(left="64", right=None, name=False, ocr={"line": {"en": ["64 '65"]}})
    assert s["decide"](row, {}, "phase")["right"] == "65"
    assert s["decide"](dict(row, name=True), {}, "phase")["right"] is None
    assert s["decide"](dict(row, left="63"), {}, "phase")["left"] is None
    for lines in [["64 65", "65 66"], ["65 64"], ["64 65 ×1"], ["64 66"]]:
        assert s["read_line"]({"ocr": {"line": {"en": lines}}}) is None
