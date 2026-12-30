import runpy
from pathlib import Path

d = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/replay-shot-drafts.py"))


def candidate(source):
    return dict(rank=1, clip=dict(sourceSha256=source, runId="run", startUs=0, endUs=100))


def query(mode, source):
    check = dict(source=source, hold=False, overlap=["鸭子"], missing=[], facts=["绿头鸭"])
    return mode, dict(checks=[check]), [candidate(source)]


def test_retry_only_when_needed_and_report_exhaustion():
    inputs = [query("hybrid", "a"), query("semantic", "b")]
    trace, _, pick = d["loop"](inputs, [])
    assert len(trace) == 1 and pick["mode"] == "hybrid"
    trace, first, pick = d["loop"](inputs, [pick])
    assert len(trace) == 2 and first["repeatUs"] == 100 and pick["mode"] == "semantic"
    assert d["loop"]([("hybrid", {}, []), ("semantic", {}, [])], [])[1:] == (None, None)


def test_review_cannot_move_between_clips_or_claim_vote_by_default():
    hit = candidate("a")
    old = dict(
        text="鸭子", **hit, id="s", votes={"fixed": "支持", "reverse": "不符", "one": "支持"}
    )
    assert not d["review"]("鸭子", hit, [old])["accepted"]
    assert "ids" not in d["review"]("钓鱼", hit, [old])
    hit["clip"] = {**hit["clip"], "endUs": 101}
    assert "ids" not in d["review"]("鸭子", hit, [old])
