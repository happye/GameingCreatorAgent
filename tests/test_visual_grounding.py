import runpy
from pathlib import Path

import pytest
from test_inspection_http import workspace


def test_group_score_separates_extra_missing_and_invalid():
    compare = runpy.run_path("scripts/compare-shot-groups.py")
    metrics = compare["score"](
        [
            dict(expected=["火球"], group=["火球", "遮罩"], single=[]),
            dict(expected=[], group=None, single=[]),
        ]
    )
    assert metrics["group"] == dict(exact=0, missedLabels=0, extraLabels=1, invalid=1)
    assert metrics["single"] == dict(exact=1, missedLabels=1, extraLabels=0, invalid=0)
    assert metrics["changed"] == 2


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


def test_transient_selection_and_ocr_proposals():
    import numpy as np

    burst = runpy.run_path("scripts/find-shot-transients.py")
    plain = np.zeros((90, 160), dtype=np.int16)
    spike = plain.copy()
    spike[20:30, 40:50] = 230
    assert burst["score"](plain, spike, plain) == (230, 4, 2)
    assert burst["score"](plain, spike, spike)[0] == 0
    ocr = runpy.run_path("scripts/review-shot-pickup-panels.py")
    assert ocr["parse"]('{"小麦":2,"等级":"3","苹果":0}') == {"小麦": 2}
    assert ocr["parse"]('{"小麦":2,"小麦":3}') == {}
    assert ocr["corroborate"]({"小麦": 2, "星": 1}, ["小 麦 × 2", "获得星"]) == {"小麦": 2}
    assert ocr["corroborate"]({"小麦": 2}, ["小麦 ×2", "小麦 ×3"]) == {}
    assert ocr["corroborate"]({"小麦": 2}, ["小麦 ×20", "白菜 ×2"]) == {}


def test_extract_automatic_terms_by_sentence(tmp_path):
    m = runpy.run_path("scripts/bind-shot-clock.py")
    img = tmp_path / "frame.jpg"
    img.write_bytes(b"test")
    label = "夜空划过的流星亮线"
    vision = {
        "labels": [label],
        "sources": [
            {
                "sha": "src",
                "confirmed": {
                    label: {
                        "tags": [label],
                        "file": str(img),
                        "sha256": m["digest"](img),
                        "us": 7000000,
                    }
                },
            }
        ],
    }
    timing = {
        "result": {
            "words": [
                {"start": 1, "end": 2, "text": "流星"},
                {"start": 4, "end": 5, "text": "流星"},
            ]
        }
    }
    receipt = {
        "audio": {"sampleRate": 100},
        "captionSpans": [
            {"text": "看流星", "endSample": 300},
            {"text": "流星划过", "endSample": 600},
        ],
    }
    targets, gaps = m["sentence_targets"](vision, timing, receipt)
    assert [(t["sentence"], t["term"], t["start"]) for t in targets] == [(2, "流星", 4)]
    assert len(gaps) == 1
    receipt["captionSpans"][1]["text"] = "看流星"
    assert m["sentence_targets"](vision, timing, receipt)[0] == []


@pytest.mark.browser
def test_batch_evidence_preserves_clocks_rejects_conflict_and_undo(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        result = page.evaluate("""async ()=>{
            const {batchEvidence}=await import("/assets/studio/align-shot.js");
            const rows=["吉他","流星","街道"].map((line,i)=>({line,startFrame:300*i,frames:300,
                choice:{clip:{startUs:0,endUs:10000000,sourceSha256:"old"}}}));
            const plan={local:true,asset:{assetJobId:"a",receiptSha256:"b"},rows,effects:[{shot:3,camera:{}}]};
            const sources=[{id:"r",sourceSha256:"new",completedEligible:true,durationUs:9000000,
                sourceClock:{videoStartUs:0,videoEndUs:9000000}}];
            const targets=rows.slice(0,2).map((r,i)=>({term:r.line,sentence:i+1,start:3+i*10,end:4+i*10,
                anchorUs:8000000,sha:"new"}));
            const rec={job:"a",receipt:"b",schemaVersion:2,targets,gaps:[]};
            const out=batchEvidence(plan,sources,[rec,rec]);
            const conflict=batchEvidence(plan,sources,[rec,{...rec,targets:[{...targets[1],anchorUs:7000000}]}]);
            return [out.applied.length,out.rows.map(r=>r.startFrame),out.effects[0].shot,
                out.original===plan,plan.rows.length,conflict.applied.length,conflict.skipped.length];
        }""")
        assert result == [2, [0, 135, 300, 435, 600], 5, True, 3, 1, 1]
        browser.close()


@pytest.mark.browser
def test_moving_fill_ignores_static_overlay_and_flash(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        result = page.evaluate("""async ()=>{
            const {movingFill}=await import("/assets/studio/shot-review.js");
            const sample=(n,color=[35,195,240])=>Uint8Array.from(
                Array.from({length:144},(_,i)=>i<n?color:[25,25,25]).flat());
            return [movingFill([sample(9),sample(55),sample(110)]),
                movingFill([sample(56),sample(55),sample(56)]),
                movingFill([sample(0),sample(80,[255,255,255]),sample(0)]),
                movingFill([sample(0),sample(80),sample(0)])];
        }""")
        assert result == [True, False, False, False]
        browser.close()


def test_popup_requires_matching_drop_and_adjacent_reads(tmp_path):
    m = runpy.run_path("scripts/find-shot-popups.py")
    assert m["parse_pair"]('{"图1":[780,2150],"图2":[true,123]}', 2) == [[780, 2150], None]
    rows = [
        dict(
            index=i,
            us=i * 100000,
            bar=[20, 100, 75, 105],
            origin=[600, 330],
            box=[665, 350, 735, 380],
            sha=str(i),
            pair=pair,
        )
        for i, pair in enumerate([[320, 2930], [320, 2930], [780, 2150], [780, 2150]])
    ]
    assert [e["anchorUs"] for e in m["drops"](rows)] == [200000]
    assert not m["drops"](rows[:3])
    assert not m["drops"]([dict(r, pair=[781, 2150]) if r["index"] >= 2 else r for r in rows])
    assert not m["drops"]([dict(r, origin=[60, 330]) if r["index"] >= 2 else r for r in rows])
    assert not m["drops"]([dict(r, us=r["us"] + 1000000) if r["index"] >= 2 else r for r in rows])
    bind = runpy.run_path("scripts/bind-shot-clock.py")
    f = tmp_path / "crop.png"
    f.write_bytes(b"sample")
    label = "飘字780，血量2150"
    record = dict(
        file=str(f),
        tags=[label],
        sha256=m["lib"]["digest"](f),
        us=200000,
        previousUs=100000,
        followingUs=300000,
    )
    vision = dict(
        kind="popup", labels=[label], sources=[dict(sha="source", confirmed={label: record})]
    )
    timing = dict(result=dict(words=[dict(start=1, end=1.4, text="飘字")]))
    for text in [
        label,
        "看这里，" + label + "。",
        "飘字780，血量21500",
        "飘字2150，血量780",
        "不是" + label,
    ]:
        receipt = dict(audio=dict(sampleRate=100), captionSpans=[dict(text=text, endSample=200)])
        targets, _ = bind["sentence_targets"](vision, timing, receipt)
        assert bool(targets) == (text in [label, "看这里，" + label + "。"])


def test_numeric_speech_requires_both_fields_in_order(tmp_path):
    bind = runpy.run_path("scripts/bind-shot-clock.py")
    label = "飘字780，血量2150"
    f = tmp_path / "crop.png"
    f.write_bytes(b"test")
    r = dict(
        file=str(f),
        tags=[label],
        sha256=bind["digest"](f),
        us=10300000,
        previousUs=10100000,
        followingUs=10400000,
    )
    vision = dict(kind="popup", labels=[label], sources=[dict(sha="source", confirmed={label: r})])
    receipt = dict(
        audio=dict(sampleRate=100),
        captionSpans=[dict(text="这一击扣了780点，血量还剩2150。\n", endSample=500)],
    )

    def match(a, b):
        words = [
            dict(start=1.2, end=2.0, text=a),
            dict(start=2, end=3, text="点血量还剩"),
            dict(start=3, end=4, text=b),
        ]
        return bind["sentence_targets"](vision, dict(result=dict(words=words)), receipt)[0]

    (row,) = match("七百八十", "两千一百五十")
    assert row["term"] == "780" and row["start"] == 1.2 and row["resultEnd"] == 4
    assert match("780", "2150")
    assert bind["numeric_cue"]("受到780点伤害，生命值降至2150点。", label) == "780"
    assert bind["numeric_cue"]("没有受到780点伤害，生命值降至2150点。", label) is None
    assert bind["numeric_cue"]("掉了2150点血，血量剩下780点。", label) is None
    assert not match("一千七百八十", "两千一百五十")
    assert not match("七百八十", "21500")
    assert not match("2150", "780")
    assert not match("七百八十", "")


def test_combo_requires_stable_fields_in_one_panel():
    hud = runpy.run_path("scripts/find-shot-hud.py")

    def row(us, pair, other=None, x=200):
        return dict(us=us, crop=pair, large=other or pair, box=[x, 50, x + 354, 194])

    good = [12, 9782]
    wrong = [10, 9782]
    seq = [row(100000, wrong), row(200000, good), row(300000, good)]
    assert hud["stable_groups"](seq) == [seq[1:]]
    assert not hud["stable_groups"]([row(1, good), row(2, good, wrong)])
    assert not hud["stable_groups"]([row(1, good), row(2, good, x=550)])
    assert not hud["stable_groups"]([row(1, good), row(500000, good)])

    def anchor(name):
        return dict(us=700000, lines=[dict(words=[dict(text=name, x=100, y=140, width=122)])])

    assert hud["anchors"]([anchor("COMBO")]) == [(700000, [76, 108, 430, 252])]
    assert not hud["anchors"]([anchor("COM")])
    bind = runpy.run_path("scripts/bind-shot-clock.py")
    label = "连击12，累计伤害9782"
    assert bind["numeric_cue"]("再看12连击，累计伤害到了9782点。", label) == "12"
    assert bind["numeric_cue"]("打到10连击，累计伤害是9782点。", label) is None
    assert bind["numeric_cue"]("打到12连击，累计伤害是97820点。", label) is None


def test_sapi_word_clock_checks_both_rates():
    offsets = runpy.run_path("scripts/measure-hud-voice.py")["offsets"]
    low = [(0, 5, 1000000), (0, 5, 5000000)]
    high = [(0, 5, 1378125), (0, 5, 6890625)]
    words = offsets("4914点", low, high, 0, 22050, 0)
    assert words == [dict(text="4914点", start=0.1, end=0.5)]
    with pytest.raises(ValueError):
        offsets("4914点", low, low, 0, 22050, 0)
