"""Exact whole-line matching and scope of the historical rough-cut claim."""

from dataclasses import replace

import pytest
from test_script_origin import setup_origin

from gamingcreator.application.screen_text_reports import BoundScreenTextFrame, ScreenTextLine
from gamingcreator.ui import script_origin, script_text


def _frame():
    return BoundScreenTextFrame(
        "a" * 32,
        "b" * 64,
        "frame",
        1500000,
        (
            ScreenTextLine("北门铭牌", True),
            ScreenTextLine("LEVEL 7", True),
            ScreenTextLine("战斗", True),
            ScreenTextLine("1000", True),
            ScreenTextLine("非可信内容", False),
        ),
    )


def test_rough_cut_matches_only_likely_complete_literal_phrases():
    lines = [
        "去北门铭牌。",
        "LEVEL 7！",
        "LEVEL 70。",
        "北门。",
        "A_LEVEL 7",
        "战斗1000",
        "非可信内容。",
    ]
    hits = [None] * len(lines)
    ambiguous = set()
    script_text._collect(lines, _frame(), "d" * 64, "e" * 64, hits, ambiguous)
    assert [item and item["word"] for item in hits] == [
        "北门铭牌",
        "LEVEL 7",
        None,
        None,
        None,
        None,
        None,
    ]
    assert not ambiguous


@pytest.mark.parametrize(
    "other",
    [
        {"evidence_id": "frame-2", "time_us": 2000000},
        {"run_id": "f" * 32, "source_sha256": "d" * 64},
    ],
)
def test_rough_cut_never_prefers_one_of_several_candidates(other):
    first = _frame()
    hits, ambiguous = [None], set()
    for frame in (first, replace(first, **other), first):
        script_text._collect(["去北门铭牌。"], frame, "d" * 64, "e" * 64, hits, ambiguous)
    assert hits == [None] and ambiguous == {0}


def test_text_claim_is_bound_to_all_used_sources_and_never_the_unspoken_tail():
    jobs, request, report = setup_origin()
    claim = request["scriptOrigin"]
    claim["methods"][0] = "screenText"
    first = request["manualClips"][0]
    with pytest.raises(ValueError):
        script_origin.describe(jobs, request["projectId"], request["manualClips"], claim)
    hit = dict(
        index=0,
        runId=first["runId"],
        sourceSha256=first["sourceSha256"],
        frameId="frame",
        frameUs=first["startUs"],
        frameSha256="f" * 64,
        reportSha256="b" * 64,
        word="第一句",
    )
    claim["screenText"] = dict(runIds=[first["runId"]], digest="d" * 64, witnesses=[hit])
    script_origin.bind(jobs, request, report, creating=True)
    script_origin.bind(jobs, request, report)
    other = [*request["manualClips"]]
    other[1] = dict(other[1], runId="b" * 32)
    with pytest.raises(ValueError):
        script_origin.describe(jobs, request["projectId"], other, claim)
    hit["frameUs"] = first["endUs"]
    with pytest.raises(ValueError):
        script_origin.describe(jobs, request["projectId"], request["manualClips"], claim)
    hit.update(index=2, frameUs=request["manualClips"][2]["startUs"])
    claim["methods"] = ["duration", "duration", "screenText"]
    with pytest.raises(ValueError):
        script_origin.describe(jobs, request["projectId"], request["manualClips"], claim)
