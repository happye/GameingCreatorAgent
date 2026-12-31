import runpy
from pathlib import Path

g = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "guard-shot-visual-diversity.py"))


def cue(words, required=(), missing=()):
    return dict(overlap=words, required=required, missing=missing, hold=False)


def test_repeated_span_retains_first_and_defers_without_dropping():
    v = g["v"]
    x = [("a", 5, 15), ("b", 0, 10), ("a", 25, 35)]
    assert v["order"](x, 80) == ([0, 1, 2], 0)
    assert v["order"](v["view"](x, {"a": 0, "b": 5}), 80) == ([0, 2, 1], 1)


def test_protect_old_review_and_action_cues():
    spans = [("a", 0, 10), ("a", 0, 10), ("a", 10, 20), ("a", 20, 30)]
    cues = [cue(["得到"])] * 4
    assert g["rerank"](spans, cues, 4) == (0, 2, 3)
    for veto in ([0], [3]):
        assert g["rerank"](spans, cues, 4, veto) == (0, 1, 2)
    cues[1] = cue(["得到"], ["拾取"])
    assert g["rerank"](spans, cues, 4) == (0, 1, 2)
    cues[3] = cue(["得到"], ["拾取"])
    assert g["rerank"](spans, cues, 4) == (0, 2, 3)


def test_no_new_coverage_keeps_order():
    assert g["rerank"]([("a", 0, 10)] * 5, [cue([])] * 5, 5) == (0, 1, 2)
