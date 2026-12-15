"""The origin is a declaration, backed by verified source and voice clocks only."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_manual_selection import prepared_source

from gamingcreator.application.manual_selection import build_manual_report
from gamingcreator.ui import script_origin


def setup_origin():
    timeline, original = prepared_source("a")
    clips = []
    for i, frames in enumerate((13, 14, 3)):
        start = 600_000 + i * 1_000_000
        clips.append(dict(original, startUs=start, endUs=start + (frames * 1_000_000 + 29) // 30))
    claim = dict(
        schemaVersion="script-first-origin-v1",
        selectionClaim="whole-recording-v1",
        narrationAssetJobId="b" * 32,
        narrationReceiptSha256="c" * 64,
        methods=["filename", "inferred", "duration"],
    )
    request = dict(
        projectId="artifacts/project",
        manualClips=clips,
        brief={"targetDuration": 1},
        scriptOrigin=claim,
    )
    report = build_manual_report(clips, (timeline,), request["brief"])

    def timing(job, project, receipt):
        if job != "b" * 32 or project != "artifacts/project" or receipt != "c" * 64:
            raise ValueError("foreign recording")
        return {
            "sampleRate": 24000,
            "sampleCount": 21600,
            "spans": [
                dict(startSample=0, endSample=10400, text="第一句。"),
                dict(startSample=10400, endSample=21200, text="第二句。"),
                dict(startSample=21200, endSample=21600, text=" "),
            ],
        }

    return SimpleNamespace(narration_timing=timing), request, report


def test_exact_frame_count_and_legacy_manual_selection():
    jobs, request, report = setup_origin()
    plan = report["plans"][0]
    script_origin.bind(jobs, {k: v for k, v in request.items() if k != "scriptOrigin"}, report)
    assert "scriptOrigin" not in plan and plan["structure"] == "手动选段"
    script_origin.bind(jobs, request, report, creating=True)
    script_origin.bind(jobs, request, report)
    assert plan["scriptOrigin"]["outputFrames"] == 30
    assert plan["scriptOrigin"]["tailFrames"] == 3
    assert report["understandingVerified"] is False
    assert all(row["evidenceIds"] == [] for row in plan["segments"])
    assert "第一句" not in str(plan)
    for key, value in (("outputStartFrame", 1), ("endUs", 999999), ("outputFrames", 16)):
        forged = deepcopy(report)
        forged["plans"][0]["segments"][0][key] = value
        with pytest.raises(ValueError):
            script_origin.bind(jobs, request, forged)
    plan["scriptOrigin"]["methods"] = ["matched"] * 3
    with pytest.raises(ValueError):
        script_origin.bind(jobs, request, report)


@pytest.mark.parametrize(
    "change",
    [
        {"verification": "all-automatic"},
        {"selectionClaim": "semantic"},
        {"methods": ["duration"]},
        {"methods": ["manual", "matched", "filename"]},
        {"methods": ["duration", "filename", "matched"]},
        {"narrationReceiptSha256": "a" * 64},
        {"narrationAssetJobId": "e" * 32},
        {"schemaVersion": "not-a-schema"},
    ],
)
def test_reject_invalid_claim_or_voice(change):
    jobs, request, report = setup_origin()
    request["scriptOrigin"].update(change)
    with pytest.raises(ValueError):
        script_origin.bind(jobs, request, report, creating=True)


def test_reject_overlapping_samples_or_wrong_sentence_order():
    jobs, request, _ = setup_origin()
    clips = request["manualClips"]
    claim = request["scriptOrigin"]
    with pytest.raises(ValueError, match="逐句"):
        script_origin.describe(jobs, request["projectId"], [clips[1], clips[0], clips[2]], claim)
    clips[1]["startUs"] -= 1_000_000
    clips[1]["endUs"] -= 1_000_000
    with pytest.raises(ValueError, match="重复"):
        script_origin.describe(jobs, request["projectId"], clips, claim)
