"""Evidence-backed highlights must not become partial B-roll of their neighbors."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_creation_modes import ASSET, brief, material, plan

from gamingcreator.application.creative_planner import plan_creation
from gamingcreator.application.edit_decision import select_edit_decision
from gamingcreator.application.rendering import validate_render_plan
from gamingcreator.domain.time import SourceRange


@pytest.mark.parametrize("duration", [8, 12])
@pytest.mark.parametrize("fps", [24, 30, 60])
def test_adjacent_highlights_keep_both_full_observations_before_context(duration, fps):
    clips = material([["接近对手"], ["完成反杀"], ["完成连杀"], ["走向宝箱"]])
    report = plan_creation(brief("highlight", duration, ("反杀", "连杀")), clips, fps)
    report["brief"] = {"targetDuration": duration}
    selected = plan(report, "highlight-evidence")
    rows = selected["segments"]
    assert [r["eventId"] for r in rows] == (
        ["e1", "e2"] if duration == 8 else ["e0", "e1", "e2", "e3"]
    )
    first = 1 if duration == 8 else 2
    for index, label in enumerate(("反杀", "连杀"), 1):
        row = rows[first + index - 2]
        assert row["role"] == f"高光 · {label}"
        assert row["outputFrames"] == 4 * fps
        assert row["startUs"] == index * 4_000_000 and row["endUs"] == (index + 1) * 4_000_000
        assert row["topicUses"][0]["observationQuote"] == "完成" + label
        assert selected["topicCoverage"][index - 1] == {
            "topic": label,
            "status": "source-matched",
            "shotIndexes": [first + index - 1],
        }
    assert all(not r.get("topicUses") for r in rows if not r["role"].startswith("高光"))
    timeline = SimpleNamespace(
        run=SimpleNamespace(run_id="run", asset=ASSET), events=tuple(c.event for c in clips)
    )
    edl = select_edit_decision(report, "highlight-evidence")
    assert validate_render_plan(edl, report, (timeline,)).frames == duration * fps


def test_a_repeated_requested_label_cannot_displace_the_second_requested_highlight():
    clips = material([["反杀"], ["又一次反杀"], ["完成连杀"]])
    selected = plan(
        plan_creation(brief("highlight", 8, ("反杀", "连杀")), clips, 30), "highlight-evidence"
    )
    assert [r["role"] for r in selected["segments"]] == ["高光 · 反杀", "高光 · 连杀"]


def test_a_too_long_highlight_must_not_claim_coverage_as_context():
    clips = material([["完成反杀"], ["完成连杀"]])
    selected = plan(
        plan_creation(brief("highlight", 6, ("反杀", "连杀")), clips, 30), "highlight-evidence"
    )
    assert [r["role"] for r in selected["segments"]] == ["高光 · 反杀"]
    assert [r["topic"] for r in selected["topicCoverage"]] == ["反杀"]
    assert any("连杀" in note for note in selected["advisories"])


def test_overlapping_or_cropped_observations_do_not_gain_evidence():
    clips = material([["完成反杀"], ["完成连杀"], ["主播欢呼"]])
    overlap = replace(
        clips[1],
        event=replace(
            clips[1].event, source_range=SourceRange(2_000_000, 6_000_000, ASSET.duration_us)
        ),
    )
    cropped = replace(clips[2], source_range=SourceRange(8_000_000, 11_000_000, ASSET.duration_us))
    selected = plan(
        plan_creation(brief("highlight", 12), (clips[0], overlap, cropped), 30),
        "highlight-evidence",
    )
    assert [r["topic"] for r in selected["topicCoverage"]] == ["反杀"]
    assert [r["eventId"] for r in selected["segments"]] == ["e0"]


@pytest.mark.parametrize("fps", [24, 25, 30, 60])
def test_missing_trailing_context_returns_its_unused_frames_to_existing_lead_in(fps):
    source = material([["走向对手"], ["完成反杀"], ["完成连杀"], ["结束"]])
    clips = tuple(
        replace(
            clip,
            event=replace(
                clip.event,
                source_range=SourceRange(i * 2_000_000, (i + 1) * 2_000_000, ASSET.duration_us),
            ),
        )
        for i, clip in enumerate(source)
    )
    selected = plan(plan_creation(brief("highlight", 3), clips, fps), "highlight-evidence")
    assert [
        (s["role"], s["startUs"], s["endUs"], s["outputFrames"]) for s in selected["segments"]
    ] == [
        ("铺垫", 1_000_000, 2_000_000, fps),
        ("高光 · 反杀", 2_000_000, 4_000_000, 2 * fps),
    ]
    assert all("短于目标时长" not in note for note in selected["advisories"])
    # When both exterior sides are usable, do not take two seconds on the first
    # one at the expense of the other.
    full = plan(plan_creation(brief("highlight", 6), clips, fps), "highlight-evidence")
    assert [s["outputFrames"] for s in full["segments"]] == [fps, 2 * fps, 2 * fps, fps]


def test_no_extra_lead_in_beyond_context_cap_or_original_framing():
    first, center = material([["前景"], ["完成反杀"]])
    selected = plan(plan_creation(brief("highlight", 8), (first, center), 30), "highlight-evidence")
    assert [r["outputFrames"] for r in selected["segments"]] == [60, 120]
    first = replace(first, source_range=SourceRange(3_500_000, 4_000_000, ASSET.duration_us))
    short = plan(plan_creation(brief("highlight", 5), (first, center), 30), "highlight-evidence")
    assert [r["outputFrames"] for r in short["segments"]] == [15, 120]
    assert any("短于目标时长" in note for note in short["advisories"])
