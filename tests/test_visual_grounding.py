import runpy
from pathlib import Path

import pytest
from test_inspection_http import workspace


def test_per_image_vote_and_support():
    m = runpy.run_path(str(Path("scripts/index-shot-evidence.py")))
    assert m["parse_votes"]('{"图1":[1],"2":[2],"3":[0]}', 4, ["a", "b"]) == [
        ["a"],
        ["b"],
        None,
        None,
    ]
    assert m["parse_votes"]('{"1":[1],"图1":[]}', 1, ["a"]) == [None]
    frames = [dict(us=t, tags=["a"]) for t in (0, 1000000, 1166667, 1800000)]
    assert m["strongest"](frames, "a") == frames[1:3]
    assert not m["strongest"](frames[:1], "a")


def test_ambiguous_word_and_ocr_votes():
    bind = runpy.run_path("scripts/bind-shot-clock.py")
    words = [dict(text="流", start=1, end=1.2), dict(text="星", start=1.2, end=1.5)]
    assert bind["occurrences"](words, "流星") == [(1, 1.5)]
    assert len(bind["occurrences"](words * 2, "流星")) == 2
    vote = runpy.run_path("scripts/evaluate-shot-ocr-consensus.py")["decide"]
    assert vote([{"64"}, {"65"}, {"64"}], 2) == "64"
    assert vote([{"64"}, {"65"}], 1) is None


@pytest.mark.browser
def test_visual_recut_uses_correct_source_and_preserves_end(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        b = runtime.chromium.launch(headless=True)
        p = b.new_page()
        p.goto(base + "/studio")
        result = p.evaluate("""async ()=>{
            const {applyEvidence}=await import("/assets/studio/align-shot.js");
            const clip={startUs:0,endUs:10000000,sourceSha256:"old"};
            const plan={local:true,asset:{assetJobId:"x",receiptSha256:"r"},
                rows:[{startFrame:0,frames:300,line:"流星",choice:{clip}}]};
            const sources=[{id:"run",sourceSha256:"new",completedEligible:true,durationUs:9000000,
                sourceClock:{videoStartUs:0,videoEndUs:9000000}}];
            const record={schemaVersion:1,job:"x",receipt:"r",term:"流星",start:3,end:4,
                anchorUs:8000000,sha:"new"};
            const [a,z]=applyEvidence(plan,sources,record).rows;
            let rejected=0;
            for (const edit of [{sha:"unknown"},{receipt:"other"},{start:12},{term:"猫"}]){
                try{applyEvidence(plan,sources,{...record,...edit})}catch{rejected++}
            }
            return [a.choice.clip.sourceSha256,a.choice.clip.startUs,z.startFrame+z.frames,
                z.choice.clip.sourceSha256,plan.rows.length,rejected];
        }""")
        b.close()
        assert result == ["new", 4500000, 300, "old", 1, 4]
