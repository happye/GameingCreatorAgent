"""Material scores follow the master-plan weights and never invent unmeasured dimensions."""

from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from gamingcreator.application.creative_planner import CreationClip, plan_creation
from gamingcreator.application.material_scoring import (
    WEIGHTS,
    VisualSample,
    advisories,
    score_materials,
)
from gamingcreator.domain.creation import CreativeBrief
from gamingcreator.domain.media import MediaAsset, MediaStream
from gamingcreator.domain.models import SemanticEvent
from gamingcreator.domain.time import SourceRange


def asset(sha="a"):
    return MediaAsset(
        "media" + sha,
        Path(f"{sha}.mp4"),
        sha * 64,
        (MediaStream(0, "video", Fraction(1, 1), 0, 120),),
        Fraction(0),
        120_000_000,
        "probe",
    )


def clip(index, facts, seconds=4, tags=(), uncertainty=None, source=None):
    source = source or asset()
    start = index * 4_000_000
    return CreationClip(
        source,
        SemanticEvent(
            f"e{index}",
            source.media_id,
            "run",
            SourceRange(start, start + int(seconds * 1_000_000), 120_000_000),
            tuple(facts),
            tuple(tags),
            (f"evidence{index}",),
            "visual",
            uncertainty,
        ),
    )


def brief(topics=(), duration=12):
    return CreativeBrief(
        "游戏", "feature_showcase", ("bilibili",), duration, "目标", "新玩家", "简洁", topics, ()
    )


def test_weights_match_master_plan_and_sum_to_one():
    assert sum(WEIGHTS.values()) == 1
    assert WEIGHTS["briefMatch"] == Fraction(1, 4) and WEIGHTS["technicalQuality"] == Fraction(
        1, 20
    )


def test_unmeasured_dimensions_stay_unknown_and_total_uses_measured_weight_only():
    clips = [
        clip(0, ["角色奔跑", "跳跃", "旋转"], tags=("跑酷",)),
        clip(1, ["角色奔跑"], seconds=0.75, uncertainty="画面遮挡"),
        clip(2, ["角色奔跑"]),
    ]
    scores = score_materials(brief(), clips)
    first, second = scores[("run", "e0")], scores[("run", "e1")]
    for name in ("visualQuality", "emotionalIntensity", "narrativeValue", "briefMatch"):
        assert first["parts"][name] is None
    assert first["coverage"] == 0.4  # clarity .15 + novelty .10 + platform .10 + technical .05
    assert first["total"] == 1.0
    # Shared description halves novelty; 0.75 s halves platform fit; uncertainty halves quality.
    assert second["parts"]["novelty"] == 0.5
    assert second["parts"]["platformFit"] == 0.5
    assert second["parts"]["technicalQuality"] == 0.5
    assert second["total"] < first["total"]


def test_brief_match_counts_mandatory_topics():
    clips = [clip(0, ["新英雄登场"]), clip(1, ["新英雄登场", "限时活动"])]
    scores = score_materials(brief(("新英雄", "限时活动")), clips)
    assert scores[("run", "e0")]["parts"]["briefMatch"] == 0.5
    assert scores[("run", "e1")]["parts"]["briefMatch"] == 1.0
    assert scores[("run", "e0")]["coverage"] == 0.65


def test_visual_score_uses_only_own_frames_inside_selected_candidate():
    original = clip(0, ["场景变化"])
    framed = replace(
        original,
        event=replace(original.event, evidence_ids=("before", "inside", "end", "other-run")),
        source_range=SourceRange(1_000_000, 3_000_000, original.asset.duration_us),
    )
    samples = {
        ("run", "before"): VisualSample(999_999, "a" * 64, 255),
        ("run", "inside"): VisualSample(1_000_000, "b" * 64, 0),
        ("run", "end"): VisualSample(3_000_000, "c" * 64, 255),
        ("other", "other-run"): VisualSample(2_000_000, "d" * 64, 255),
    }
    score = score_materials(brief(), [framed], samples)[("run", "e0")]
    assert score["version"] == "material-score-v2"
    assert score["parts"]["visualQuality"] == 0 and score["coverage"] == 0.55
    assert score["visualRange"] == {"startUs": 1_000_000, "endUs": 3_000_000}
    assert score["visualSamples"] == [
        {"evidenceId": "inside", "timeUs": 1_000_000, "sha256": "b" * 64, "lumaSpread": 0}
    ]


def test_visual_score_can_change_the_showcase_opening():
    clips = tuple(clip(i, [f"片段{i}"]) for i in range(10))
    samples = {
        ("run", f"evidence{i}"): VisualSample(i * 4_000_000, "a" * 64, 255 if i == 7 else 0)
        for i in range(10)
    }
    base = plan_creation(brief(), clips, 30)
    ranked = plan_creation(brief(), clips, 30, visual_samples=samples)
    assert base["plans"][0]["segments"][0]["eventId"] != "e7"
    opening = ranked["plans"][0]["segments"][0]
    assert opening["eventId"] == "e7" and opening["score"]["parts"]["visualQuality"] == 1
    assert ranked["scoring"]["version"] == "material-score-v2"


def test_explicit_highlight_hook_uses_highest_generic_score_without_reordering_other_styles():
    clips = (clip(0, ["普通"]), clip(1, ["关键战斗", "跳跃", "闪避"]), clip(2, ["场景"]))
    highlight = replace(brief(("关键战斗", "转场（含对白）"), 6), content_type="highlight")

    def preview(template):
        (plan,) = plan_creation(highlight, clips, 30, template=template)["plans"]
        return [s["eventId"] for s in plan["segments"]]

    assert preview("hook-first") == ["e1", "e0", "e2"]
    assert preview("chronological") == ["e0", "e1", "e2"]
    assert preview("recommended") == ["e0", "e2", "e1"]
    legacy = plan_creation(highlight, clips, 30)["plans"]
    hook = next(plan for plan in legacy if plan["id"] == "hook-first")
    assert [s["eventId"] for s in hook["segments"]] == ["e2", "e0", "e1"]


def test_generic_highlight_score_uses_remaining_interval_even_without_frames():
    lead = clip(0, ["开场"])
    overlap = clip(1, ["关键战斗", "跳跃", "闪避"])
    overlap = replace(
        overlap,
        event=replace(overlap.event, source_range=SourceRange(1_800_000, 5_000_000, 120_000_000)),
    )
    tail = clip(2, ["收尾"])
    highlight = replace(brief(duration=6), content_type="highlight")

    def remaining(samples):
        report = plan_creation(
            highlight, (lead, overlap, tail), 30, template="chronological", visual_samples=samples
        )
        return next(s for s in report["plans"][0]["segments"] if s["eventId"] == "e1")

    row = remaining(None)
    assert row["startUs"] == 4_000_000 and row["endUs"] == 5_000_000
    assert row["score"]["parts"]["platformFit"] == 0.667
    assert row["score"]["total"] == 0.917
    assert row == remaining({("other", "frame"): VisualSample(0, "a" * 64, 255)})


def test_duplicate_highlight_analysis_does_not_dilute_generic_description_novelty():
    first = clip(0, ["开场"])
    duplicate = replace(first, event=replace(first.event, event_id="e-duplicate"))
    highlight = replace(brief(duration=6), content_type="highlight")
    report = plan_creation(
        highlight,
        (first, duplicate, clip(1, ["中段"]), clip(2, ["结尾"])),
        30,
        template="chronological",
    )
    segments = report["plans"][0]["segments"]
    assert [s["eventId"] for s in segments] == ["e0", "e1", "e2"]
    assert segments[0]["score"]["parts"]["novelty"] == 1.0


def test_highlight_generic_plan_does_not_score_a_frame_trimmed_by_overlap():
    lead = clip(0, ["开场"], seconds=6)
    overlap = clip(1, ["接续"], seconds=5)
    tail = clip(3, ["结束"])
    highlight = replace(brief(duration=12), content_type="highlight")
    samples = {("run", "evidence1"): VisualSample(5_000_000, "a" * 64, 250)}
    report = plan_creation(highlight, (lead, overlap, tail), 30, visual_samples=samples)
    generic = next(plan for plan in report["plans"] if plan["id"] == "chronological")
    segment = next(row for row in generic["segments"] if row["eventId"] == "e1")
    assert segment["startUs"] == 6_000_000
    assert segment["score"]["parts"]["visualQuality"] is None
    assert "visualRange" not in segment["score"]


def test_plan_carries_scores_legend_and_advisories():
    clips = tuple(clip(i, [f"片段{i}"], seconds=2) for i in range(3))
    report = plan_creation(brief(("片段1",), duration=12), clips, 30)
    assert report["scoring"]["weights"]["briefMatch"] == 0.25
    assert "未知" in report["scoring"]["basis"]["visualQuality"]
    for plan in report["plans"]:
        assert all("score" in segment for segment in plan["segments"])
        notes = " ".join(plan["advisories"])
        assert "素材偏少" in notes and "时长不足" in notes and "主题“片段1”只有1个片段" in notes
        assert "单一来源" in notes


@pytest.mark.parametrize("sources", [1, 2])
def test_single_source_advisory_only_when_true(sources):
    clips = [clip(i, [f"片段{i}"], source=asset("ab"[i % sources])) for i in range(4)]
    notes = advisories(brief(duration=6), clips, [], 30)
    assert any("单一来源" in note for note in notes) == (sources == 1)


def test_sampling_prefers_better_scored_clip_near_each_slot():
    facts = [[f"片段{i}"] for i in range(30)]
    facts[6] = ["角色跳跃", "空中旋转", "落地特效"]
    clips = tuple(clip(i, fact) for i, fact in enumerate(facts))
    guide = CreativeBrief("游戏", "guide", ("bilibili",), 6, "目标", "新玩家", "简洁", (), ())
    steps = plan_creation(guide, clips, 30)["plans"][0]["segments"]
    # Slots fall at 0, 10, 19, 29; the detailed clip 6 is within reach of slot 10.
    assert [s["eventId"] for s in steps] == ["e0", "e6", "e19", "e29"]


def test_guide_ends_stay_at_recording_ends_even_with_better_neighbours():
    facts = [[f"片段{i}"] for i in range(30)]
    facts[1] = facts[28] = ["角色跳跃", "空中旋转", "落地特效"]
    facts[28] = ["角色冲刺", "空中翻滚", "落地特效"]
    clips = tuple(clip(i, fact) for i, fact in enumerate(facts))
    guide = CreativeBrief("游戏", "guide", ("bilibili",), 6, "目标", "新玩家", "简洁", (), ())
    steps = plan_creation(guide, clips, 30)["plans"][0]["segments"]
    assert steps[0]["eventId"] == "e0" and steps[-1]["eventId"] == "e29"
