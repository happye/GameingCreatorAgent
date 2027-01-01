import json
import runpy
from pathlib import Path

s = runpy.run_path(str(Path(__file__).parents[1] / "scripts/score-shot-counter-arrows.py"))
parse = s["s"]["parse"]


def test_only_decimal_strings_are_converted():
    text = json.dumps([dict(id="f0", left="64", right=65)])
    assert parse(text, [39]) is None
    assert parse(text, [39], normalize=True) == [dict(id="f0", left=64, right=65)]
    for bad in ("064", "64.0", True, "64颗", "六十四", "null"):
        raw = json.dumps([dict(id="f0", left=bad, right=None)])
        assert parse(raw, [39], normalize=True) is None
    assert parse(text.replace("f0", "f1"), [39], normalize=True) is None


def test_invalid_batch_is_not_an_abstention_or_correct_negative():
    d = s["summarize"](
        {
            10: None,
            16: (None, None),
            21: (11, None),
            100: (64, 65),
            101: (64, None),
            102: (64, 65),
            103: (63, 65),
        }
    )
    assert d == dict(correct=2, wrong=[103], missing=[101], failed=[10], falsePositive=[21], run=1)


def test_do_not_complete_a_partial_arrow_by_increment():
    d = s["summarize"]({144: (65, 66), 204: (64, None), 94: (None, None)})
    assert d["correct"] == 1 and d["wrong"] == [144] and d["missing"] == [94]
