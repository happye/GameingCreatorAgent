import runpy
from pathlib import Path

s = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "review-shot-auto-zoom.py"))


def reading(frame, left=(), right=()):
    return dict(
        frame=frame, name=frame == 0, ocr=dict(left3={"en-US": left}, right3={"en-US": right})
    )


def check(*readings):
    return s["summarize"]([reading(0), *readings])


def test_never_join_different_frames():
    assert not check(reading(15, ["64"]), reading(30, [], ["65"]))["pairs"]


def test_exact_limit_and_conflict():
    a = check(reading(45, ["64"], ["65"]))
    assert a["pairs"] == [("64", "65")] and s["choice"](a, a) == "可保留放大"
    assert not check(reading(46, ["64"], ["65"]))["pairs"]
    b = check(reading(15, ["64"], ["65"]), reading(30, ["64"], ["63", "65"]))
    assert "冲突" in s["choice"](a, b)


def test_changed_or_ambiguous_numbers():
    a = check(reading(15, ["64"], ["65"]))
    b = check(reading(15, ["65"], ["66"]))
    assert "保留原片" in s["choice"](a, b)
    assert s["choice"](check(), b) == "原片待核"
