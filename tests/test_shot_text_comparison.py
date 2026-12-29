import runpy
from pathlib import Path
from types import SimpleNamespace as Obj

r = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/compare-shot-text.py"))


def test_ocr_uses_candidate_identity_source_and_interval(monkeypatch):
    t = Obj(run=Obj(asset=Obj(sha256="a")))
    e = Obj(event_id="e", candidate_id="clip-1", source_range=Obj(start_us=20, end_us=40))
    fn = r["supplement"]
    monkeypatch.setitem(fn.__globals__, "candidate_sources", lambda _: [e])
    result = fn(
        [t],
        {"a": [(19, "early"), (20, "match"), (39, "match"), (40, "late")], "b": [(21, "other")]},
    )
    assert result.candidates == (r["CandidateText"]("clip-1", ("match",)),)


def test_historical_rank_checks_identity_and_exclusive_end():
    assert r["rank"]([("b", 0, 10), ("a", 0, 5), ("a", 5, 10)], dict(source="a", times=[5])) == 3
