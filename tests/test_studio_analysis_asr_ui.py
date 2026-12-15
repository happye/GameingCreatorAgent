"""Studio decisions that start analysis and fill a word-level result from the existing APIs."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from test_inspection_http import get, workspace

ROOT = Path(__file__).resolve().parents[1]
STUDIO = ROOT / "src/gamingcreator/ui/static/studio"
NODE = shutil.which("node")


def _node(script: str):
    assert NODE
    completed = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout)


def test_analysis_and_asr_ui_decisions_match_the_http_contracts():
    payload = _node(
        f"""
        import {{ analysisStartBody, analysisJumpRun }} from {json.dumps((STUDIO / "analysis_flow.js").as_uri())};
        import {{ asrStartBody, asrDraftFromJob }} from {json.dumps((STUDIO / "asr_flow.js").as_uri())};
        import {{ unanalyzedSearchNote, unanalyzedBasketNote }} from {json.dumps((STUDIO / "guidance.js").as_uri())};
        const hash = "ab".repeat(32);
        const finished = {{status: "finished", result: {{status: "completed", runId: "run-1", resultHash: hash, wordCount: 2}}}};
        console.log(JSON.stringify({{
            start: analysisStartBody("artifacts/demo", "run-1", "5", true),
            refused: analysisStartBody("artifacts/demo", "run-1", "5", false),
            jump: analysisJumpRun(finished),
            noJump: analysisJumpRun({{status: "failed", result: null}}),
            asr: asrStartBody("artifacts/demo", "run-1", "Systran/faster-whisper-tiny"),
            draft: asrDraftFromJob({{status: "finished", result: {{runId: "run-1", resultHash: hash}}}}),
            empty: asrDraftFromJob({{status:"finished", result:{{runId:"run-1",resultHash:hash,wordCount:0}}}}),
            positive: asrDraftFromJob(finished),
            noDraft: asrDraftFromJob({{status: "failed", error: {{message: "停了"}}}}),
            search: unanalyzedSearchNote(),
            basket: unanalyzedBasketNote(),
        }}));
        """
    )
    assert payload["start"] == {
        "project": "artifacts/demo",
        "runId": "run-1",
        "confirmedMaxCny": "5",
        "consent": True,
    }
    assert payload["refused"]["consent"] is False
    assert payload["jump"] == "run-1"
    assert payload["noJump"] == ""
    assert payload["asr"] == {
        "projectId": "artifacts/demo",
        "runId": "run-1",
        "model": "Systran/faster-whisper-tiny",
    }
    assert payload["draft"] == {"enabled": True, "runId": "run-1", "resultHash": "ab" * 32}
    assert payload["empty"] is None
    assert payload["positive"] == payload["draft"]
    assert payload["noDraft"] is None
    assert "手动选段不用分析" in payload["search"]
    assert "不能按描述加入片段篮" in payload["basket"]
    assert "确认本次调用" in (STUDIO / "analysis.js").read_text(encoding="utf-8")
    assert "开始本机识别" in (STUDIO / "word_highlights.js").read_text(encoding="utf-8")
    assert "/api/asr-words" in (STUDIO / "api.js").read_text(encoding="utf-8")


def test_asr_model_list_does_not_download(tmp_path):
    pin = tmp_path / "docs/references"
    pin.mkdir(parents=True)
    source = ROOT / "docs/references/asr-models.json"
    (pin / "asr-models.json").write_bytes(source.read_bytes())
    with workspace(tmp_path) as base:
        status, _, raw = get(base, "/api/asr-models")
    payload = json.loads(raw)
    assert status == 200
    assert payload["schemaVersion"] == "asr-models-pin-v1"
    assert payload["models"] == [
        {
            "name": "Systran/faster-whisper-tiny",
            "revision": "d90ca5fe260221311c53c58e660288d3deb8d356",
            "installed": False,
        }
    ]
    assert not (tmp_path / ".cache" / "models").exists()
    assert not (tmp_path / "models").exists()


def test_analysis_reuse_quote_requires_same_source_and_all_windows():
    payload = _node(
        f"""
        import {{ checkedReuse }} from {json.dumps((STUDIO / "analysis.js").as_uri())};
        const project = "artifacts/demo", row = {{runId: "1".repeat(32), sourceSha256: "2".repeat(64)}};
        const quote = {{schemaVersion: "analysis-window-reuse-quote-v1", project, ...row,
            eligible: true, windows: 2, quoteSha256: "3".repeat(64)}};
        const rejected = [
            {{project: "artifacts/other"}}, {{runId: "4".repeat(32)}}, {{sourceSha256: "5".repeat(64)}},
            {{windows: 1}}, {{windows: 0}}, {{quoteSha256: null}}, {{eligible: false}},
        ].map(patch => {{
            try {{ checkedReuse({{...quote, ...patch}}, project, row, 2); return false; }}
            catch {{ return true; }}
        }});
        console.log(JSON.stringify({{
            valid: checkedReuse(quote, project, row, 2).quoteSha256,
            unavailable: checkedReuse({{...quote, eligible: false, windows: 1, quoteSha256: null}}, project, row, 2).eligible,
            rejected,
        }}));
        """
    )
    assert payload == {"valid": "3" * 64, "unavailable": False, "rejected": [True] * 7}


def test_batch_caps_sum_decimal_strings_without_float_or_rounding_each_item():
    result = _node(
        f"""
        import {{analysisQuoteTotal, analysisCap}} from {json.dumps((STUDIO / "analysis_flow.js").as_uri())};
        const invalid = ["", "0", "-1", " 1", "1 ", "0x10", "1_000", "NaN", "Infinity",
            "1e99999", "9e308", "1e-999", "1".repeat(65), true, 1, null];
        console.log(JSON.stringify({{
            totals: [["0.07", "1.10"], ["0.001","0.002"], ["1E-8","1.10"],
                ["0.99999999","1E-8"], ["+.70","1E+3"], ["9007199254740993.01","0.06"],
                Array(20).fill("0.07")].map(analysisQuoteTotal),
            bad: invalid.map(analysisCap),
        }}));
        """
    )
    assert result["totals"] == [
        "1.17",
        "0.003",
        "1.10000001",
        "1.00",
        "1,000.70",
        "9,007,199,254,740,993.07",
        "1.40",
    ]
    assert result["bad"] == [None] * 16


def test_partial_window_report_cannot_be_displayed_as_an_executable_quote():
    payload = _node(
        f"""
        import {{ checkedReuse }} from {json.dumps((STUDIO / "analysis.js").as_uri())};
        const project = "project", row = {{runId:"a".repeat(32), sourceSha256:"b".repeat(64)}};
        const priceVersion = "deepseek-flash-cny-2026-10-04";
        const task = {{durationUs:3000000, progress:{{plannedUploadFrames:11}},
            configuration:{{analysis:{{price_version:priceVersion}}}}}};
        const sample = {{number:2, firstSampleUs:1000000, lastSampleUs:2000000, frames:5, fingerprint:"c".repeat(64)}};
        const report = {{schemaVersion:"analysis-window-gaps-v1",readOnly:true,matchedWindows:2,
            unknownAttempts:0,frameUses:5,windows:[sample],priceVersion,onePassReservationCny:"2.016384",evidenceSha256:"d".repeat(64)}};
        const check = (changes, patch={{}}) => {{
            const quote = {{schemaVersion:"analysis-window-reuse-quote-v1", project, ...row, windows:3, eligible:false,quoteSha256:null,
                missing:{{...report,...changes}}, ...patch}};
            try {{return checkedReuse(quote,project,row,3,task).eligible === false;}}
            catch {{return false;}}
        }};
        const wrong = [
            {{matchedWindows:0}}, {{readOnly:false}}, {{unknownAttempts:1}}, {{unknownAttempts:null}},
            {{priceVersion:"other"}}, {{onePassReservationCny:"0"}}, {{frameUses:9}},
            {{windows:[sample,sample],matchedWindows:1,frameUses:10}},
            ...[{{number:0}},{{number:4}},{{lastSampleUs:3000000}},{{firstSampleUs:2200000}},{{frames:true}},{{fingerprint:"bad"}}]
                .map(patch => ({{windows:[{{...sample,...patch}}]}})),
        ].map(change=>check(change));
        console.log(JSON.stringify({{valid:check({{}}),unknown:check({{unknownAttempts:1,onePassReservationCny:null}}),
            eligible:check({{}},{{eligible:true,quoteSha256:"f".repeat(64)}}),wrong}}));
        """
    )
    assert payload == {"valid": True, "unknown": True, "eligible": False, "wrong": [False] * 14}
