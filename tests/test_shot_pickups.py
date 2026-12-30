import runpy
from pathlib import Path

m = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/score-shot-pickups.py"))


def test_name_and_count_in_one_line():
    assert m["exact_name"]("奇 想 星 × １")
    for x in ("奇想星", "奇想星×10", "奇想星1", "奇想星×、1", "奇想早×1"):
        assert not m["exact_name"](x)


def test_no_inferred_digit_and_conflicts_abstain():
    assert m["single"]([None, "64"]) == "64"
    assert m["single"](["05", "65"]) is None
    for text in ("6465", "6.5", "64.", "1"):
        assert m["two_digits"]({"en-US": {"lines": [{"text": text}]}}) is None


def test_associate_once_in_order_only_with_same_delta():
    blank = (None, None)
    rows = [
        blank,
        ("64", "65"),
        ("64", "65"),
        blank,
        ("64", "05"),
        blank,
        ("64", None),
        blank,
        ("65", "66"),
    ]
    times = [i * 500000 for i in range(len(rows))]
    assert m["associate"]({0, 3}, rows, times) == [(0, 1, "64", "65")]
    assert m["associate"]({7}, rows, times) == [(7, 8, "65", "66")]
