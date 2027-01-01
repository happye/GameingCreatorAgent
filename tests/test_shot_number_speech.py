import runpy
from pathlib import Path

lib = runpy.run_path(str(Path(__file__).parents[1] / "scripts/align-shot-number-speech.py"))


def claim(kind, begin=1000000):
    rows = [
        dict(frame=i, score=1, right="65", left="64" if i >= 16 else None) for i in range(15, 33)
    ]
    return lib["claim"](rows, dict(expected="总计65", lo=0, hi=60, names=[3]), kind, begin, 1500000)


def test_must_read_old_number_only_when_claimed():
    assert claim("total")["proxy"]
    assert not claim("change")["proxy"] and claim("change")["run"] == 17


def test_exclude_partially_covered_frame():
    assert claim("total")["first"] == 15
    assert claim("total", 1000001)["run"] == 17


def test_keyword_includes_both_values():
    text = "从六十四变成六十五颗。"
    words = [dict(start=p, us=t) for p, t in [(1, 310000), (6, 1130000), (9, 1520000)]]
    assert lib["clock"](dict(text=text, words=words, keyword=text[1:9])) == (310000, 1520000)
