"""Content-mode templates: recommended first, honest roles, render-valid frame layout."""

from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest

from gamingcreator.application.creative_planner import CreationClip, candidates, plan_creation
from gamingcreator.application.edit_decision import select_edit_decision
from gamingcreator.application.narration_script import build_narration_script
from gamingcreator.application.rendering import validate_render_plan
from gamingcreator.domain.creation import CreativeBrief
from gamingcreator.domain.media import MediaAsset, MediaStream
from gamingcreator.domain.models import EvidenceReference, SemanticEvent, TranscriptSegment
from gamingcreator.domain.time import SourceInstant, SourceRange

ASSET = MediaAsset(
    "media",
    Path("source.mp4"),
    "a" * 64,
    (MediaStream(0, "video", Fraction(1, 1), 0, 120),),
    Fraction(0),
    120_000_000,
    "probe",
)


def brief(kind, duration=12, topics=()):
    return CreativeBrief(
        "代号Atom", kind, ("bilibili",), duration, "目标", "新玩家", "简洁", topics, ()
    )


def material(facts):
    return tuple(
        CreationClip(
            ASSET,
            SemanticEvent(
                f"e{i}",
                "media",
                "run",
                SourceRange(i * 4_000_000, (i + 1) * 4_000_000, 120_000_000),
                tuple(fact),
                (),
                (f"evidence{i}",),
                "visual",
                None,
            ),
        )
        for i, fact in enumerate(facts)
    )


def plan(report, identity):
    return next(p for p in report["plans"] if p["id"] == identity)


def test_showcase_hook_first_with_more_time_and_generic_plans_kept():
    facts = [
        ["角色奔跑"],
        ["角色跳跃", "空中旋转", "落地特效"],
        ["开门"],
        ["拾取道具"],
        ["结算画面"],
    ]
    report = plan_creation(brief("feature_showcase"), material(facts), 30)
    assert [p["id"] for p in report["plans"]] == [
        "showcase",
        "chronological",
        "hook-first",
        "reverse",
    ]
    showcase = report["plans"][0]
    assert showcase["mode"] == "feature_showcase" and showcase["modeLabel"] == "玩法展示"
    segments = showcase["segments"]
    assert [s["eventId"] for s in segments] == ["e1", "e0", "e2", "e3", "e4"]
    assert [s["role"] for s in segments] == ["开场高光", "玩法展示", "玩法展示", "玩法展示", "收尾"]
    assert segments[0]["outputFrames"] > segments[1]["outputFrames"]
    assert sum(s["outputFrames"] for s in segments) <= 12 * 30
    # Generic plans keep their previous even layout and carry no roles.
    chronological = plan(report, "chronological")["segments"]
    assert all("role" not in s for s in chronological)
    assert [s["outputFrames"] for s in chronological] == [72] * 5


def test_showcase_reserves_supported_topics_and_reports_only_rendered_evidence():
    clips = list(
        material(
            [
                ["标题画面", "显眼的白色边框", "两段文字", "光效"],
                ["显示武道会（１Ｖ１）"],
                ["画面中央出现蓝色环形效果"],
                ["场地背景"],
                ["显示交流会（3V3）"],
                ["结束宣传语"],
                ["标题中显示11V1"],
            ]
        )
    )
    clips[2] = replace(
        clips[2], event=replace(clips[2].event, mechanic_tags=("技能释放", "伤害数字"))
    )
    clips[-1] = replace(clips[-1], event=replace(clips[-1].event, mechanic_tags=("伤害结算",)))
    request = brief("feature_showcase", duration=9, topics=("1V1", "3V3", "技能释放", "结算"))
    showcase = plan(plan_creation(request, tuple(clips), 30), "showcase")
    assert showcase["segments"][0]["eventId"] == "e2"
    assert showcase["topicCoverageBasis"] == "source-matched" and showcase["ready"]
    expected = {"1V1": "e1", "3V3": "e4", "技能释放": "e2"}
    for item in showcase["topicCoverage"]:
        topic = item["topic"]
        if topic == "结算":
            assert item == {"topic": topic, "status": "missing", "shotIndexes": []}
            continue
        assert item["status"] == "source-matched"
        assert [showcase["segments"][i - 1]["eventId"] for i in item["shotIndexes"]] == [
            expected[topic]
        ]
    assert showcase["segments"][0]["topicUses"][0]["evidenceKind"] == "tag"
    assert sum(row["outputFrames"] for row in showcase["segments"]) == 270


def test_showcase_fills_duration_from_unused_footage_without_losing_topic():
    clips = material([["技能释放"], ["场景"], ["武道会(1V1)"], ["角色移动"], ["结束"]])
    lengths = (1_500_000, 1_500_000, 100_000, 3_000_000, 1_500_000)
    adjusted = tuple(
        replace(
            clip,
            event=replace(
                clip.event,
                source_range=SourceRange(i * 4_000_000, i * 4_000_000 + duration, 120_000_000),
            ),
        )
        for i, (clip, duration) in enumerate(zip(clips, lengths, strict=True))
    )
    showcase = plan(plan_creation(brief("feature_showcase", 6, ("1V1",)), adjusted, 30), "showcase")
    assert showcase["topicCoverage"][0]["status"] == "source-matched"
    assert sum(row["outputFrames"] for row in showcase["segments"]) == 180


def test_guide_steps_sample_the_whole_recording_with_contiguous_numbers():
    report = plan_creation(
        brief("guide", duration=6), material([[f"步骤{i}"] for i in range(20)]), 30
    )
    steps = report["plans"][0]
    assert steps["id"] == "guide-steps" and steps["modeLabel"] == "攻略"
    segments = steps["segments"]
    assert [s["role"] for s in segments] == ["第1步", "第2步", "第3步", "第4步"]
    assert [s["eventId"] for s in segments] == ["e0", "e6", "e13", "e19"]
    assert all(s["outputFrames"] >= 45 for s in segments)


def test_guide_explicit_steps_use_observations_and_current_order():
    from gamingcreator.ui.publication_jobs import draft_copy

    req = brief("guide", duration=30, topics=("开门", "拾取钥匙", "进入地牢", "通关"))
    clips = material([["标题"], ["画面显示开门"], ["角色拾取钥匙"], ["角色进入地牢"], ["片尾"]])
    same_range = CreationClip(
        ASSET, replace(clips[3].event, event_id="e3-context", observable_facts=("地牢前通道",))
    )
    plan = plan_creation(req, (same_range, *clips), 30)["plans"][0]
    assert plan["id"] == "guide-evidence" and plan["ready"]
    assert [row["guideStep"] for row in plan["segments"]] == ["开门", "拾取钥匙", "进入地牢"]
    assert [item["status"] for item in plan["topicCoverage"]] == ["source-matched"] * 3 + [
        "missing"
    ]
    last, first = [
        dict(plan["segments"][i], clipId=str(i), outputStartFrame=start)
        for i, start in ((2, 0), (0, 90))
    ]
    rows = [last, first]
    script = build_narration_script(req, rows, 900, 30, evidenced_guide=True)
    assert [line["text"] for line in script["lines"]] == ["第1步，进入地牢", "第2步，开门"]
    copy = draft_copy(
        {"game": "示例", "contentType": "guide", "mandatoryTopics": list(req.mandatory_topics)},
        rows,
        30,
        evidenced_guide=True,
    )
    assert "00:00 第1步 进入地牢\n00:03 第2步 开门" in copy["description"]
    assert "拾取钥匙" not in copy["description"] and "通关" not in copy["title"]


def test_commentary_keeps_shared_visual_evidence_and_rebuilds_copy_after_edits():
    from gamingcreator.ui.publication_jobs import draft_copy

    topics = ("环形技能", "6880", "比分条", "结算奖励")
    req = brief("commentary", duration=24, topics=topics)
    facts = [["开场环境"], ["释放环形技能，出现伤害数字“6880”。"], ["顶部出现比分条"], ["片尾"]]
    clips = list(material(facts))
    clips[-1] = replace(clips[-1], event=replace(clips[-1].event, mechanic_tags=(topics[-1],)))
    selected = plan_creation(req, tuple(clips), 30)["plans"][0]
    assert selected["id"] == "commentary-evidence" and selected["ready"]
    assert [item["status"] for item in selected["topicCoverage"]] == ["source-matched"] * 3 + [
        "missing"
    ]
    effect, score = [
        dict(row, clipId=row["eventId"]) for row in selected["segments"] if row.get("topicUses")
    ]
    script = build_narration_script(req, [effect, score], 720, 30, evidenced_commentary=True)
    assert [line["topic"] for line in script["lines"]] == ["环形技能、6880", "比分条"]
    assert script["lines"][0]["observationQuote"] == facts[1][0]
    assert "伤害数字6880" in script["text"] and "结算奖励" not in script["text"]
    metadata = {"game": req.game, "contentType": "commentary", "mandatoryTopics": list(topics)}
    current = [dict(score, outputStartFrame=0), dict(effect, outputStartFrame=141)]
    copy = draft_copy(metadata, current, 30, evidenced_commentary=True)
    assert "00:00 比分条\n00:04 环形技能、6880" in copy["description"]
    copy = draft_copy(metadata, current[:1], 30, evidenced_commentary=True)
    assert copy["tags"] == [req.game, "游戏解说", "比分条"]


def test_campaign_topics_follow_opening_and_missing_topic_is_advised():
    facts = [["角色奔跑"], ["新英雄登场", "技能展示"], ["限时活动入口"], ["结算"]]
    report = plan_creation(brief("campaign", topics=("限时活动",)), material(facts), 30)
    campaign = report["plans"][0]
    assert campaign["id"] == "campaign-topics" and campaign["ready"]
    assert [(s["eventId"], s["role"]) for s in campaign["segments"]] == [
        ("e1", "开场"),
        ("e2", "活动主题：限时活动"),
        ("e0", "活动亮点"),
        ("e3", "收尾"),
    ]
    missing = plan_creation(brief("campaign", topics=("周年庆",)), material(facts), 30)
    # Since 2026-11-11 a topic not seen in the facts only advises; it never greys the plan out.
    assert missing["plans"][0]["ready"]
    assert any("周年庆" in note for note in missing["plans"][0]["advisories"])


def test_mode_plan_is_a_valid_render_decision():
    report = plan_creation(brief("guide"), material([[f"步骤{i}"] for i in range(5)]), 30)
    report["brief"] = {"targetDuration": 12}
    edl = select_edit_decision(report, "guide-steps")
    timeline = SimpleNamespace(
        run=SimpleNamespace(run_id="run", asset=ASSET),
        events=tuple(clip.event for clip in material([[f"步骤{i}"] for i in range(5)])),
    )
    render = validate_render_plan(edl, report, (timeline,))
    assert render.frames == sum(s["outputFrames"] for s in edl["segments"])


def test_script_wording_follows_mode_roles():
    report = plan_creation(
        brief("guide", duration=30), material([[f"打开第{i}扇门"] for i in range(3)]), 30
    )
    rows = [{**s, "clipId": s["eventId"]} for s in report["plans"][0]["segments"]]
    script = build_narration_script(brief("guide", duration=30), rows, 900, 30)
    assert "第1步，打开第0扇门" in script["text"] and "第3步，打开第2扇门" in script["text"]
    campaign = build_narration_script(brief("campaign", duration=30), rows, 900, 30)
    assert campaign["text"].endswith("快来一起参与活动。")


def test_showcase_and_campaign_cap_clip_count_for_watchable_shots():
    facts = [[f"片段{i}"] for i in range(30)]
    facts[10] = ["角色跳跃", "空中旋转"]
    report = plan_creation(brief("feature_showcase", duration=15), material(facts), 30)
    showcase = report["plans"][0]["segments"]
    # 15 seconds at about 1.5 seconds per shot -> 10 shots, opening first, evenly sampled rest.
    assert len(showcase) == 10 and showcase[0]["eventId"] == "e10"
    assert showcase[1]["eventId"] == "e0" and showcase[-1]["eventId"] == "e29"
    assert all(s["outputFrames"] >= 30 for s in showcase)
    facts[20] = ["限时活动入口"]
    campaign = plan_creation(
        brief("campaign", duration=15, topics=("限时活动",)), material(facts), 30
    )["plans"][0]["segments"]
    assert len(campaign) == 10 and campaign[1]["role"] == "活动主题：限时活动"


def test_topic_label_is_not_overwritten_by_closing():
    facts = [["开场奔跑", "特效"], ["事件甲"], ["事件乙"]]
    report = plan_creation(brief("campaign", topics=("事件甲", "事件乙")), material(facts), 30)
    assert [s["role"] for s in report["plans"][0]["segments"]] == [
        "开场",
        "活动主题：事件甲",
        "活动主题：事件乙",
    ]


def test_spoken_steps_stay_contiguous_after_edits():
    report = plan_creation(
        brief("guide", duration=30), material([[f"打开第{i}扇门"] for i in range(4)]), 30
    )
    rows = [{**s, "clipId": s["eventId"]} for s in report["plans"][0]["segments"]]
    edited = [rows[3], rows[0], rows[2]]  # second step deleted, last moved first
    text = build_narration_script(brief("guide", duration=30), edited, 900, 30)["text"]
    assert "第1步，打开第3扇门" in text and "第2步，打开第0扇门" in text
    assert "第3步，打开第2扇门" in text and "第4步" not in text
    from gamingcreator.ui.publication_jobs import draft_copy

    metadata = {"game": "示例", "contentType": "guide"}
    current = [
        dict(row, outputStartFrame=frame) for row, frame in zip(edited, [0, 105, 210], strict=True)
    ]
    current[1].pop("role")  # A replacement no longer has its original role.
    copy = draft_copy(metadata, current, 30, sequential_plan="guide-steps")
    assert copy["description"].splitlines()[-3:] == ["00:00 第1步", "00:03 第2步", "00:07 第3步"]
    assert rows[3]["role"] == "第4步"


def test_remaining_modes_are_recommended_with_their_own_structures():
    facts = [[f"片段{i}"] for i in range(20)]
    facts[3] = ["角色跳跃", "空中旋转", "落地特效"]
    facts[12] = ["新英雄登场", "技能展示"]
    clips = material(facts)
    commentary = plan_creation(brief("commentary", duration=15), clips, 30)["plans"][0]
    assert commentary["id"] == "commentary-segments" and commentary["modeLabel"] == "游戏解说"
    roles = [s["role"] for s in commentary["segments"]]
    assert roles[0] == "开场" and roles[-1] == "结尾" and len(roles) == 5
    live = plan_creation(brief("live_cut", duration=15), clips, 30)["plans"][0]
    assert live["id"] == "live-cut" and live["ready"]
    assert sum(row["outputFrames"] for row in live["segments"]) <= 450
    events = [row["eventId"] for row in live["segments"]]
    assert events == sorted(events, key=lambda e: int(e[1:]))
    assert live["segments"][0]["endUs"] == live["segments"][1]["startUs"]
    highlight = plan_creation(brief("highlight", duration=6), clips, 30)["plans"][0]
    assert highlight["id"] == "highlight-climax"
    assert (
        highlight["segments"][-1]["eventId"] == "e3"
        and highlight["segments"][-1]["role"] == "候选片段"
    )
    ad = plan_creation(brief("ad", duration=15, topics=("新英雄",)), clips, 30)["plans"][0]
    assert ad["id"] == "ad-evidence-hook" and ad["modeLabel"] == "广告/买量"
    assert ad["segments"][0]["role"] == "开场钩子"
    assert ad["segments"][0]["eventId"] == "e12"
    assert ad["segments"][-1]["role"] == "号召背景"


def test_ad_variants_never_pad_with_identical_or_unproven_footage():
    request = brief("ad", duration=4, topics=("武道会",))
    clips = material([["武道会1V1"]])
    report = plan_creation(request, clips, 30, template="ad-variants")
    assert [row["id"] for row in report["plans"]] == ["ad-evidence-hook"]
    assert "只有一套" in report["candidateCountReason"]
    with pytest.raises(ValueError, match="当前素材不足以生成所选结构"):
        plan_creation(request, material([["本局未出现武道会"]]), 30, template="ad-variants")
    with pytest.raises(ValueError, match="无效的剪辑方案结构"):
        plan_creation(brief("highlight"), clips, 30, template="ad-variants")


def test_ad_variants_use_different_footage_order_and_only_current_selling_points():
    from gamingcreator.application.ad_cut import stale_spoken_selling_points
    from gamingcreator.ui.publication_jobs import draft_copy

    topics = ("武道会", "积分争夺", "完全破坏", "自动掉宝")
    req = brief("ad", duration=20, topics=topics)
    clips = material([["武道会1V1"], ["积分争夺3V3"], ["未见建筑完全破坏"], ["环形技能"], ["片尾"]])
    report = plan_creation(req, clips, 30)
    direct, demo = report["plans"][:2]
    assert [direct["id"], demo["id"]] == ["ad-evidence-hook", "ad-evidence-demo"]
    opted_in = plan_creation(req, clips, 30, template="ad-variants")
    assert opted_in["selectedTemplate"] == "ad-variants"
    assert opted_in["plans"] == [direct, demo]
    assert "candidateCountReason" not in opted_in
    assert plan_creation(req, clips, 30, template="recommended")["plans"] == [direct]
    assert plan_creation(req, clips, 30, template="ad-evidence-demo")["plans"] == [demo]
    assert direct["contentSignature"] != demo["contentSignature"]
    assert [variant["segments"][0]["eventId"] for variant in (direct, demo)] == ["e0", "e1"]
    assert all(row["status"] == "missing" for row in direct["topicCoverage"][2:])
    rows = [dict(row, clipId=row["eventId"]) for row in demo["segments"]]
    args = {"ad_plan": demo["id"]}
    script = build_narration_script(req, rows, 600, 30, **args)
    assert script["text"].endswith("打开游戏，试试这些玩法。")
    assert [line["topic"] for line in script["lines"]] == ["积分争夺", "武道会"]
    after = [dict(rows[0], endUs=5_000_000), *rows[1:]]
    assert stale_spoken_selling_points(script["text"], rows, after) == ("积分争夺",)
    script = build_narration_script(req, after, 600, 30, **args)
    assert "积分争夺" not in script["text"]
    copy = draft_copy(
        {"game": req.game, "contentType": "ad", "mandatoryTopics": list(topics)}, after, 30, **args
    )
    assert copy["tags"] == [req.game, "广告/买量", "武道会"]
    assert "打开游戏，试试这些玩法" in copy["description"]
    short = replace(
        clips[0],
        event=replace(clips[0].event, source_range=SourceRange(0, 3_990_000, ASSET.duration_us)),
    )
    narrow = plan_creation(req, (short, *clips[1:]), 30)["plans"][0]
    assert narrow["topicCoverage"][0]["status"] == "missing"


def test_highlight_keeps_observation_with_context_and_removes_trimmed_claims():
    from gamingcreator.ui.publication_jobs import draft_copy

    facts = [
        ["未出现反杀提示"],
        ["角色接近对手"],
        ["敌人被击中后倒地"],
        ["角色收刀站立"],
        ["蓝色球体从平台掉落"],
    ]
    clips = material(facts)
    req = brief("highlight", 8, ("反杀",))
    report = plan_creation(req, clips, 30)
    report["brief"] = {"targetDuration": 8}
    selected = plan(report, "highlight-evidence")
    rows = selected["segments"]
    assert [(row["eventId"], row["startUs"], row["endUs"]) for row in rows] == [
        ("e1", 6_000_000, 8_000_000),
        ("e2", 8_000_000, 12_000_000),
        ("e3", 12_000_000, 14_000_000),
    ]
    assert rows[1]["topicUses"][0]["observationQuote"] == facts[2][0]
    assert rows[1]["evidenceIds"] == ["evidence2"]
    assert not any("rangeProvenance" in row for row in rows)
    edl = select_edit_decision(report, "highlight-evidence")
    timeline = SimpleNamespace(
        run=SimpleNamespace(run_id="run", asset=ASSET), events=tuple(clip.event for clip in clips)
    )
    assert validate_render_plan(edl, report, (timeline,)).frames == 240
    metadata = {"game": req.game, "contentType": "highlight", "mandatoryTopics": ["反杀"]}
    copy = draft_copy(metadata, rows, 30, evidenced_highlight=True)
    assert copy["tags"] == [req.game, "高光", "击倒"] and "00:02 击倒" in copy["description"]
    revised = draft_copy(metadata, [dict(rows[1], startUs=9_000_000)], 30, evidenced_highlight=True)
    assert revised["tags"] == [req.game, "高光"]
    cropped = replace(clips[2], source_range=SourceRange(9_000_000, 12_000_000, 120_000_000))
    assert plan_creation(req, (*clips[:2], cropped, *clips[3:]), 30)["plans"][0]["id"] == (
        "highlight-climax"
    )
    negative = material([["敌人未被击杀，随后继续移动"], ["击杀数为0"], ["并非反杀"]])
    assert plan_creation(req, negative, 30)["plans"][0]["id"] == "highlight-climax"


@pytest.mark.parametrize(
    "previous,current,omit",
    [
        ("角色沿道路奔跑", ["没有继续沿道路奔跑，镜头转向新出现的宝箱"], False),
        ("角色沿道路奔跑", ["角色继续沿道路奔跑，未进入新区域"], True),
        ("角色未奔跑", ["角色继续沿道路奔跑"], False),
        ("角色沿道路奔跑", ["可能继续沿道路奔跑"], False),
        ("角色沿道路奔跑", ["角色继续沿道路奔跑，随后抵达村庄"], False),
        ("角色沿道路奔跑", ["角色继续沿道路奔跑，未抵达，随后进入新区域"], False),
        ("角色沿道路奔跑", ["角色继续沿道路奔跑，随后拾取道具"], False),
        ("角色沿道路奔跑", ["继续沿道路观察，另一人奔跑"], False),
        ("角色沿道路奔跑", ["继续沿道路观察", "另一人奔跑"], False),
        ("角色沿道路奔跑", ["角色未奔跑，随后继续沿道路奔跑"], True),
    ],
)
def test_live_cut_repetition_requires_affirmed_travel_in_both_shots(previous, current, omit):
    clips = material([[previous], current, ["最后一幕"]])
    clips = tuple(replace(c, event=replace(c.event, mechanic_tags=("移动",))) for c in clips)
    report = plan_creation(brief("live_cut"), clips, 30)
    live = plan(report, "live-cut")
    assert [row["eventId"] for row in live["segments"]] == (
        ["e0", "e2"] if omit else ["e0", "e1", "e2"]
    )
    assert any("重复移动 1 段" in note for note in live["advisories"]) is omit
    assert all(row["outputFrames"] == 120 for row in live["segments"])


def test_live_cut_keeps_contiguous_speech_and_skips_observed_idle():
    facts = [
        ["画面切换到加载界面"],
        ["角色沿着红毯向前奔跑"],
        ["角色继续沿着红毯奔跑"],
        ["多人对战时出现伤害数字"],
        ["等待复活"],
        ["主播欢呼"],
        ["黑屏"],
        ["等待匹配"],
    ]
    clips = material(facts)
    speech = TranscriptSegment("media", SourceRange(15_000_000, 22_000_000, 120_000_000), "解说")
    req = brief("live_cut", duration=16)
    report = plan_creation(req, clips, 30, transcripts={"run": (speech,)})
    report["brief"] = {"targetDuration": 16}
    live = plan(report, "live-cut")
    assert [row["eventId"] for row in live["segments"]] == ["e1", "e3", "e4", "e5"]
    assert all(row["outputFrames"] == 120 for row in live["segments"])
    assert any("重复移动 1 段" in note and "等待 1 段" in note for note in live["advisories"])
    edl = select_edit_decision(report, "live-cut")
    timeline = SimpleNamespace(
        run=SimpleNamespace(run_id="run", asset=ASSET), events=tuple(clip.event for clip in clips)
    )
    assert validate_render_plan(edl, report, (timeline,)).frames == 480
    short = plan(
        plan_creation(replace(req, target_duration=8), clips, 30, transcripts={"run": (speech,)}),
        "live-cut",
    )
    assert [row["eventId"] for row in short["segments"]] == ["e1"]
    assert any("整段对话" in note for note in short["advisories"])
    framed = replace(clips[4], source_range=SourceRange(17_500_000, 20_000_000, 120_000_000))
    with_gap = (*clips[:4], framed, *clips[5:])
    short = plan(
        plan_creation(
            replace(req, target_duration=8), with_gap, 30, transcripts={"run": (speech,)}
        ),
        "live-cut",
    )
    assert [row["eventId"] for row in short["segments"]] == ["e1"]
    long = plan(plan_creation(req, with_gap, 30, transcripts={"run": (speech,)}), "live-cut")
    assert [row["eventId"] for row in long["segments"]] == ["e1", "e3", "e4", "e5"]
    assert long["segments"][2]["startUs"] == 17_500_000
    assert any("转写跨出可用取材区间" in note for note in long["advisories"])


def test_new_mode_scripts_open_and_close_in_their_own_words():
    rows = [{"clipId": "a", "scriptDraft": "角色奔跑", "outputStartFrame": 0}]
    ad = build_narration_script(brief("ad", duration=30), rows, 900, 30)["text"]
    assert ad.startswith("一起来玩代号Atom。") and ad.endswith("现在就来体验。")
    commentary = build_narration_script(brief("commentary", duration=30), rows, 900, 30)["text"]
    assert commentary.endswith("感谢收看。")


def test_local_render_history_reorders_generic_structures_only():
    from gamingcreator.application.creation_feedback import plan_preferences

    facts = [f"画面{i}出现敌人" for i in range(6)]
    template = plan_creation(brief("feature_showcase"), material(facts), 30)
    assert template["ordering"] == {"basis": "template", "renderedByPlan": {}}
    summary = {
        "rows": [
            {"planId": "reverse", "render": True},
            {"planId": "reverse", "render": True},
            {"planId": "chronological", "render": False},
            {"planId": "hook-first", "render": True},
        ]
    }
    habits = plan_preferences(summary)
    assert habits == {"hook-first": 1, "reverse": 2}
    report = plan_creation(brief("feature_showcase"), material(facts), 30, habits)
    ids = [p["id"] for p in report["plans"]]
    # The content-mode template stays first (recommended); habits move the generic orders.
    assert ids[0] == template["plans"][0]["id"] and report["plans"][0]["mode"]
    assert ids[1:] == ["reverse", "hook-first", "chronological"]
    assert report["plans"][1]["localRenders"] == 2 and report["plans"][1]["rankedByHistory"]
    assert "localRenders" not in report["plans"][3]
    assert report["ordering"]["basis"] == "local-render-history"
    # History never decorates the mode template, and an unmoved structure is not "ranked".
    mode_id = template["plans"][0]["id"]
    same = plan_creation(
        brief("feature_showcase"), material(facts), 30, {mode_id: 5, "chronological": 1}
    )
    assert "localRenders" not in same["plans"][0]
    assert same["plans"][1]["id"] == "chronological" and not same["plans"][1]["rankedByHistory"]
    assert same["ordering"]["basis"] == "template"
    assert plan_creation(brief("feature_showcase"), material(facts), 30, {"x": 0, "y": True})[
        "ordering"
    ] == {"basis": "template", "renderedByPlan": {}}


def test_edit_habit_trim_suggestion_shortens_records_and_skips_when_rare():
    from gamingcreator.application.creation_feedback import TRIM_TIP, trim_suggestion

    facts = [f"画面{i}出现敌人" for i in range(6)]
    clips = material(facts)
    baseline = plan_creation(brief("feature_showcase"), clips, 30)
    # High trim share (>=3 and >=50%) applies 1s cap and records the rule.
    heavy = {"裁剪": 5, "删镜头": 1, "变速": 1}
    assert trim_suggestion(heavy)["applied"] is True
    shortened = plan_creation(brief("feature_showcase"), clips, 30, edit_kinds=heavy)
    tip = shortened["ordering"]["editHabits"]["trimSuggestion"]
    assert tip["applied"] is True and tip["rule"] == "max-output-seconds-per-segment=1"
    assert tip["trimEdits"] == 5 and tip["totalEditEvents"] == 7
    assert shortened["ordering"]["editHabits"]["editKinds"] == heavy
    for plan in shortened["plans"]:
        assert plan["advisories"][0] == TRIM_TIP
        assert all(segment["outputFrames"] <= 30 for segment in plan["segments"])
    # At least one plan had a longer baseline segment that the cap actually cuts.
    assert any(
        before["outputFrames"] > after["outputFrames"]
        for before, after in zip(
            baseline["plans"][0]["segments"], shortened["plans"][0]["segments"], strict=False
        )
    )
    # Rare trims: record observations, do not change durations or tip.
    light = {"裁剪": 1, "删镜头": 4}
    assert trim_suggestion(light)["applied"] is False
    rare = plan_creation(brief("feature_showcase"), clips, 30, edit_kinds=light)
    assert rare["ordering"]["editHabits"]["trimSuggestion"]["applied"] is False
    assert TRIM_TIP not in rare["plans"][0]["advisories"]
    assert [s["outputFrames"] for s in rare["plans"][0]["segments"]] == [
        s["outputFrames"] for s in baseline["plans"][0]["segments"]
    ]
    # edit_kinds=None keeps the pre-T9 ordering shape (no editHabits key).
    assert "editHabits" not in baseline["ordering"]


def test_recommended_single_preview_uses_ready_creator_choice_without_overriding_explicit():
    from gamingcreator.application.creation_feedback import CreatorStructureChoice

    clips = material([["角色奔跑"], ["跳跃", "落地", "躲避"], ["结算"], ["过场"]])
    goal = brief("highlight")
    saved = CreatorStructureChoice("a" * 32, "chronological", "b" * 64)

    def create(template, choice=saved):
        return plan_creation(goal, clips, 30, template=template, creator_feedback=choice)

    default = create("recommended", None)
    assert default["plans"][0]["id"] != saved.source_plan_id
    preferred = create("recommended")
    (selected,) = preferred["plans"]
    assert selected["id"] == "chronological" and selected["rankedByCreatorFeedback"]
    assert preferred["ordering"]["creatorFeedback"] == {**saved.to_json(), "applied": True}
    assert preferred["selectedTemplate"] == "recommended"
    explicit = create("hook-first")
    (hook,) = explicit["plans"]
    assert hook["id"] == "hook-first" and not explicit["ordering"]["creatorFeedback"]["applied"]
    saved_hook = replace(saved, source_plan_id="hook-first")
    using_hook = create("recommended", saved_hook)
    assert using_hook["plans"][0]["segments"] == hook["segments"]
    assert using_hook["ordering"]["creatorFeedback"]["applied"] is True
    fallback = create("recommended", replace(saved, source_plan_id="unsupported"))
    assert fallback["plans"] == default["plans"]
    assert fallback["ordering"]["creatorFeedback"]["applied"] is False
    short = plan_creation(goal, clips[:1], 30, template="recommended", creator_feedback=saved)
    assert short["plans"] == plan_creation(goal, clips[:1], 30, template="recommended")["plans"]
    assert short["ordering"]["creatorFeedback"]["applied"] is False


def test_showcase_publication_only_promises_retained_evidence_in_edit_order():
    from gamingcreator.ui.publication_jobs import draft_copy

    clips = list(material([["领取奖励，领奖完成"], ["技能展示"], ["移动"], ["过场"]]))
    clips[2] = replace(clips[2], event=replace(clips[2].event, mechanic_tags=("闪避",)))
    goal = brief("feature_showcase", topics=("领奖", "技能展示", "闪避", "未拍到的地图"))
    report = plan_creation(goal, tuple(clips), 30)
    rows = select_edit_decision(report, "showcase")["segments"]
    marked = {use["topic"]: row for row in rows for use in row.get("topicUses", [])}
    metadata = {
        "game": goal.game,
        "contentType": goal.content_type,
        "mandatoryTopics": list(goal.mandatory_topics),
    }
    reordered = [
        dict(marked["闪避"], outputStartFrame=0),
        dict(marked["技能展示"], outputStartFrame=90),
    ]
    copy = draft_copy(metadata, reordered, 30, evidenced_showcase=True)
    assert copy["title"].endswith("：闪避、技能展示")
    assert copy["tags"][2:] == ["闪避", "技能展示"]
    assert "重点讲闪避、技能展示。" in copy["description"]
    assert "领奖" not in str(copy) and "未拍到的地图" not in str(copy)
    # Stale text, unauthoritative tags or a cut without any evidence cannot inherit the brief.
    stale = dict(marked["技能展示"], scriptDraft="空白画面", role="镜头")
    assert draft_copy(metadata, [stale], 30, evidenced_showcase=True)["tags"] == [
        goal.game,
        "玩法展示",
    ]
    assert "领奖" not in str(draft_copy(metadata, [], 30, evidenced_showcase=True))
    assert "领奖" in draft_copy(metadata, [], 30)["tags"]


def test_commentary_chapters_follow_cut_not_original_template_positions():
    from gamingcreator.ui.publication_jobs import draft_copy

    metadata = {"game": "示例", "contentType": "commentary", "mandatoryTopics": []}
    original = ["开场", "解说段1", "解说段2", "解说段3", "结尾"]
    current = [
        dict(role=original[i], outputStartFrame=n * 105, outputFrames=120)
        for n, i in enumerate((4, 3, 1, 0))
    ]
    copy = draft_copy(metadata, current, 30, sequential_plan="commentary-segments")
    assert copy["description"].splitlines()[-4:] == [
        "00:00 开场",
        "00:03 解说段1",
        "00:07 解说段2",
        "00:10 结尾",
    ]
    single = draft_copy(metadata, current[:1], 30, sequential_plan="commentary-segments")
    assert single["description"].endswith("00:00 开场")
    assert current[0]["role"] == "结尾"


def test_live_cut_distinguishes_denials_from_transcripts_and_other_positive_clauses():
    clips = list(
        material(
            [
                ["加载中，没有对话"],
                ["等待匹配，未发生战斗"],
                ["没有对话，加载中"],
                ["未出现加载画面"],
                ["等待匹配，没有对话；主播欢呼"],
                ["加载中，未发生战斗，但角色释放技能"],
                ["黑屏，没有人说话"],
                ["加载中，未见明显对话"],
                ["加载中，无对白"],
            ]
        )
    )
    for i, tag in ((0, "对话"), (1, "战斗"), (3, "加载中"), (7, "对话"), (8, "对白")):
        clips[i] = replace(clips[i], event=replace(clips[i].event, mechanic_tags=(tag,)))
    req = brief("live_cut", duration=36)
    transcript = TranscriptSegment(
        "media", SourceRange(24_000_000, 26_000_000, 120_000_000), "解说"
    )
    selected = plan(plan_creation(req, clips, 30, transcripts={"run": (transcript,)}), "live-cut")
    assert [row["eventId"] for row in selected["segments"]] == ["e3", "e4", "e5", "e6"]
    # An explicit user requirement outranks automatic idle trimming.
    requested = replace(req, mandatory_topics=("等待匹配",))
    selected = plan(plan_creation(requested, clips, 30), "live-cut")
    assert [row["eventId"] for row in selected["segments"]] == ["e1", "e3", "e4", "e5"]


def test_live_cut_numbers_source_events_in_one_block_and_renumbers_legacy_chapters():
    from gamingcreator.ui.publication_jobs import draft_copy

    footage = material([["行走"], ["主播欢呼"], ["抵达"]])
    selected = plan(plan_creation(brief("live_cut", duration=12), footage, 30), "live-cut")
    assert [row["role"] for row in selected["segments"]] == [
        "实况1 · 优先保留原声",
        "实况2 · 优先保留原声",
        "实况3",
    ]
    metadata = {"game": "实况样例", "contentType": "live_cut"}
    legacy = [dict(role="实况", outputFrames=120), dict(role="实况", outputFrames=120)]
    copy = draft_copy(metadata, legacy, 30, sequential_plan="live-cut")
    assert copy["description"].endswith("00:00 实况1\n00:04 实况2")


@pytest.mark.parametrize(
    ("fact", "tag"),
    [
        ("击杀数为零", "kill"),
        ("0 次击杀", "击杀"),
        ("０次击杀", "kill"),
        ("击杀失败", "kill"),
        ("击杀次数：０", "击杀"),
        ("无稀有掉落", "rare-drop"),
        ("未获得稀有掉落", "稀有掉落"),
        ("击杀数: 0，角色跑动", "kill"),
        ("主播没有欢呼", "主播反应"),
    ],
)
def test_denied_highlight_cannot_be_revived_by_a_matching_tag(fact, tag):
    clip = material([[fact]])[0]
    tagged = replace(clip, event=replace(clip.event, mechanic_tags=(tag,)))
    for source in (clip, tagged):
        selected = plan_creation(brief("highlight", 4), (source,), 30)["plans"][0]
        assert selected["id"] == "highlight-climax"
        assert not any(row.get("topicUses") for row in selected["segments"])


@pytest.mark.parametrize(
    ("fact", "label"),
    [
        ("已取得10次击杀", "击杀"),
        ("无伤击杀首领", "击杀"),
        ("击杀数为零，随后出现稀有掉落", "稀有掉落"),
        ("击杀失败；随后反杀", "反杀"),
        ("无稀有掉落，但实际击杀对手", "击杀"),
        ("没有击杀。随后完成击杀", "击杀"),
        ("10 次击杀，随后返回主界面", "击杀"),
    ],
)
def test_positive_highlights_keep_the_exact_source_observation(fact, label):
    selected = plan_creation(brief("highlight", 4), material([[fact]]), 30)["plans"][0]
    assert selected["id"] == "highlight-evidence"
    (use,) = selected["segments"][0]["topicUses"]
    assert use["topic"] == label
    assert use["observationQuote"] == fact


@pytest.mark.parametrize(
    "denial",
    [
        "不支持联机",
        "无联机模式",
        "联机功能暂不可用",
        "暂不支持“联机”",
        "未开放联机",
        "当前不支持多人联机",
        "联机模式尚未开放",
        "联机已禁用",
        "可能支持联机",
    ],
)
def test_denied_ad_claims_do_not_become_selling_points_or_unverified_script_lines(denial):
    from gamingcreator.ui.publication_jobs import draft_copy

    req = brief("ad", duration=12, topics=("联机",))
    footage = material([[denial], ["角色奔跑"], ["开启关卡"]])
    ad = plan_creation(req, footage, 30)["plans"][0]
    assert ad["id"] == "ad-hook"
    assert "主题缺少完整卖点画面依据：联机" in ad["advisories"]
    rows = [dict(row, clipId=row["eventId"]) for row in ad["segments"]]
    assert all(not row.get("topicUses") for row in rows)
    script = build_narration_script(
        req,
        rows,
        360,
        30,
        ad_plan=ad["id"],
        knowledge=[{"text": "联机全面开放。", "entryId": "stale", "citation": "旧版"}],
    )
    assert "联机" not in script["text"]
    assert not script["citations"]
    metadata = {"game": req.game, "contentType": "ad", "mandatoryTopics": ["联机"]}
    assert "联机" not in str(draft_copy(metadata, rows, 30, ad_plan=ad["id"]))


def test_ad_variants_keep_independent_positive_claims_and_recheck_old_rendered_evidence():
    from gamingcreator.application.ad_cut import stale_spoken_selling_points
    from gamingcreator.application.creation_subtitles import ad_caption_fallback
    from gamingcreator.ui.publication_jobs import draft_copy

    req = brief("ad", duration=20, topics=("联机", "换装", "连招"))
    metadata = {
        "game": req.game,
        "contentType": "ad",
        "mandatoryTopics": list(req.mandatory_topics),
    }
    facts = [["不支持联机，支持换装"], ["连招演示"], ["跑动"], ["跳跃"], ["片尾"]]
    direct, demo = plan_creation(req, material(facts), 30)["plans"][:2]
    for ad in (direct, demo):
        assert [item["status"] for item in ad["topicCoverage"]] == [
            "missing",
            "source-matched",
            "source-matched",
        ]
        rows = [dict(row, clipId=row["eventId"]) for row in ad["segments"]]
        anchor = next(row for row in rows if row["eventId"] == "e0")
        assert anchor["topicUses"][0]["observationQuote"] == facts[0][0]
        # Simulate an immutable pre-fix result with an unsupported extra mapping.
        anchor["topicUses"].append(dict(anchor["topicUses"][0], topic="联机"))
        assert stale_spoken_selling_points("支持联机。", rows, rows) == ("联机",)
        script = build_narration_script(req, rows, 600, 30, ad_plan=ad["id"])
        assert (
            "联机" not in script["text"] and "换装" in script["text"] and "连招" in script["text"]
        )
        copy = draft_copy(metadata, rows, 30, ad_plan=ad["id"])
        assert "联机" not in str(copy) and set(copy["tags"]) == {
            req.game,
            "广告/买量",
            "换装",
            "连招",
        }
        clock = SimpleNamespace(
            start_frames=[r["outputStartFrame"] for r in rows],
            frames=sum(r["outputFrames"] for r in rows),
            fps=30,
        )
        cues = ad_caption_fallback(clock, {"selectedPlan": ad["id"], "segments": rows}, ())
        labels = " ".join(cue.text for cue in cues)
        assert "联机" not in labels and "换装" in labels and "连招" in labels
        assert anchor["topicUses"][-1]["topic"] == "联机"
    affirmative = material([["支持联机"], ["换装"], ["连招"]])
    ad = plan_creation(req, affirmative, 30)["plans"][0]
    assert ad["topicCoverage"][0]["status"] == "source-matched"


@pytest.mark.parametrize(
    "fact",
    [
        "未见跳跃、战斗、击杀或联机",
        "战斗和击杀都没有发生，联机也未开放",
        "战斗、击杀与联机均为零次",
        "暂无战斗、击杀、联机画面",
        "预告片展示连杀，实际还没发生",
        "仅预告双人联机，即将上线",
        "联机将在下一版开放",
        "尚未开放“联机”",
        "联机模式仅预告",
        "联机仅为预告",
        "多人联机暂不开放",
        "没有无伤击杀",
    ],
)
def test_temporal_claims_and_coordinated_denials_are_not_observations(fact):
    from gamingcreator.application.ad_cut import _supports
    from gamingcreator.application.highlight_cut import _matches
    from gamingcreator.application.live_cut import _signals
    from gamingcreator.application.showcase_topics import asserted_clause

    (clip,) = material([[fact]])
    assert not _signals(clip, ("联机",), (), 30)[0].key
    assert not _matches(clip)
    assert not _supports(fact, "联机")
    assert not asserted_clause(fact, "联机")


@pytest.mark.parametrize(
    "fact",
    [
        "没有对话但出现战斗和击杀并支持联机",
        "未见掉落。战斗取得 １０ 次击杀，支持联机",
        "未开放联机，更新后实测双人联机；没有失败，随后击杀",
        "击杀数０，随后击杀。联机暂不可用，重连后联机成功",
    ],
)
def test_independent_positive_mentions_keep_complete_source_quote(fact):
    from gamingcreator.application.ad_cut import _supports
    from gamingcreator.application.highlight_cut import _matches
    from gamingcreator.application.live_cut import _signals

    (clip,) = material([[fact]])
    assert _matches(clip).quote == fact
    assert _supports(fact, "联机")
    assert _signals(clip, (), (), 30)[0].key


def test_denied_tags_never_improve_score_opening_or_topic_coverage():
    from gamingcreator.application.material_scoring import score_materials
    from gamingcreator.application.showcase_topics import gameplay_opening, topic_matches

    denied, valid, ending = material([["没有释放技能"], ["角色奔跑"], ["结算画面"]])
    tagged = replace(denied, event=replace(denied.event, mechanic_tags=("释放技能", "技能")))
    assert not gameplay_opening(tagged)
    assert topic_matches("未能释放技能", "技能")
    clips = (tagged, valid, ending)
    for mode in ("feature_showcase", "guide", "commentary", "campaign"):
        request = brief(mode, topics=("技能",))
        score = score_materials(request, clips)["run", "e0"]
        assert score["parts"]["briefMatch"] == 0
        report = plan_creation(request, clips, 30)
        selected = report["plans"][0]
        assert not any(s.get("topicUses") for s in selected["segments"])
        assert all(s.get("role") != "活动主题：技能" for s in selected["segments"])
        assert any("技能" in message for message in selected["advisories"])
        for variant in report["plans"][1:]:
            assert any("技能" in note for note in variant["advisories"])


def test_new_copy_rechecks_legacy_denials_without_mutating_receipts():
    from copy import deepcopy

    from gamingcreator.ui.publication_jobs import draft_copy

    fact = "未开放联机，更新后实测双人联机"
    other = "未能释放技能"
    row = {
        "clipId": "clip",
        "outputStartFrame": 0,
        "scriptDraft": fact + "；" + other,
        "guideStep": "技能、联机",
        "topicUses": [
            {"topic": topic, "evidenceKind": "fact", "observationQuote": quote}
            for topic, quote in (("技能", other), ("联机", fact))
        ],
    }
    original = deepcopy(row)
    for kind, options in (
        ("guide", {"evidenced_guide": True}),
        ("commentary", {"evidenced_commentary": True}),
        ("feature_showcase", {"prefer_showcase_topics": True}),
    ):
        req = brief(kind, 30, topics=("技能", "联机"))
        script = build_narration_script(req, [row], 900, 30, **options)
        assert "技能" not in script["text"] and "未开放" not in script["text"]
        assert "联机" in script["text"]
        if kind == "commentary":
            assert script["lines"][0]["observationQuote"] == fact
        metadata = {"game": req.game, "contentType": kind, "mandatoryTopics": ["技能", "联机"]}
        if kind == "feature_showcase":
            options = {"evidenced_showcase": True}
        copy = draft_copy(metadata, [row], 30, **options)
        assert "联机" in copy["tags"] and "技能" not in copy["tags"]
        assert row == original


def test_campaign_narration_and_copy_prefer_affirmed_topics_not_requested_denials():
    from gamingcreator.ui.publication_jobs import draft_copy

    req = brief("campaign", 20, ("联机", "攀爬"))
    clips = material([["战斗、击杀与联机均为零次"], ["更新后实测攀爬"], ["片尾"]])
    selected = plan_creation(req, clips, 30)["plans"][0]
    rows = [dict(row, clipId=row["eventId"]) for row in selected["segments"]]
    assert "活动主题：攀爬" in [row["role"] for row in rows]
    script = build_narration_script(req, rows, 600, 30)
    assert "攀爬" in script["text"] and "联机" not in script["text"]
    metadata = {"game": req.game, "contentType": "campaign", "mandatoryTopics": ["联机", "攀爬"]}
    denied = next(row for row in rows if row["eventId"] == "e0")
    denied["role"] = "活动主题：联机"
    copy = draft_copy(metadata, rows, 30)
    assert "攀爬" in copy["tags"] and "联机" not in str(copy)


def test_no_damage_is_not_a_denial_of_the_following_gameplay():
    from gamingcreator.application.ad_cut import _supports
    from gamingcreator.application.showcase_topics import asserted_clause

    for phrase, topic in [("无伤通关", "通关"), ("无伤击杀首领", "击杀")]:
        assert asserted_clause(phrase, topic) == phrase
        assert _supports(phrase, topic)
        assert not asserted_clause("没有" + phrase, topic)
        assert not _supports("没有" + phrase, topic)


@pytest.mark.parametrize(
    ("topic", "kind", "quote", "retained"),
    [
        ("击杀", "fact", "击杀仅为预告", False),
        ("击杀", "fact", "击杀只在预告片出现", False),
        ("击杀", "fact", "击杀均为零次", False),
        ("击杀", "fact", "击杀仅为预告，随后击毙敌人", True),
        ("击杀", "tag", "kill", True),
        ("击杀", "tag", "multi-kill", False),
        ("击杀", "other", "击杀", False),
        ("Boss 攻击", "fact", "Boss 跃起并扑向玩家", True),
        ("Boss 攻击", "tag", "boss攻击", True),
        ("极限操作", "fact", "玩家丝血存活", True),
    ],
)
def test_highlight_draft_rechecks_saved_evidence_not_legacy_labels(topic, kind, quote, retained):
    from copy import deepcopy

    from gamingcreator.ui.publication_jobs import draft_copy

    brief = {"game": "测试", "contentType": "highlight", "mandatoryTopics": [topic]}
    row = {
        "role": f"高光 · {topic}",
        "scriptDraft": topic,
        "startUs": 0,
        "endUs": 2000000,
        "outputFrames": 60,
        "topicUses": [
            {
                "topic": topic,
                "evidenceKind": kind,
                "observationQuote": quote,
                "sourceStartUs": 0,
                "sourceEndUs": 2000000,
            }
        ],
    }
    original = deepcopy(row)
    copy = draft_copy(brief, [row], 30, evidenced_highlight=True)
    assert (topic in copy["tags"]) == retained
    assert (topic in copy["title"]) == retained
    assert (f"00:00 {topic}" in copy["description"]) == retained
    assert row == original
    trimmed = draft_copy(brief, [dict(row, startUs=1000000)], 30, evidenced_highlight=True)
    assert topic not in trimmed["tags"] and topic not in trimmed["description"]


@pytest.mark.parametrize("framing", ["usable", "default", "cuts-witness"])
def test_ad_basis_accepts_explicit_playable_framing_for_modern_vision_spans(framing):
    clips = material([["靠近墙壁"], ["玩家完成攀爬"], ["角色施放环形技能"], ["走向出口"]])
    observations = (
        (0, 2_000_000),
        (4_000_000, 5_000_001),
        (8_000_000, 9_000_001),
        (10_000_000, 12_000_000),
    )
    frames = (
        (0, 1_000_000),
        (4_000_000, 5_000_000),
        (8_000_000, 9_000_000),
        (10_000_000, 11_000_000),
    )
    events = []
    evidence = []
    for index, (clip, (start, end), points) in enumerate(
        zip(clips, observations, frames, strict=True)
    ):
        refs = []
        for suffix, point in enumerate(points):
            ref = f"frame-{index}-{suffix}"
            refs.append(ref)
            evidence.append(
                EvidenceReference(
                    ref,
                    ASSET.media_id,
                    "image",
                    SourceInstant(point, ASSET.duration_us),
                    Path(f"{ref}.jpg"),
                    "a" * 64,
                    "fixture",
                )
            )
        events.append(
            replace(
                clip.event,
                source_range=SourceRange(start, end, ASSET.duration_us),
                evidence_ids=tuple(refs),
            )
        )
    timeline = SimpleNamespace(
        run=SimpleNamespace(run_id="run", asset=ASSET),
        events=tuple(events),
        evidence=tuple(evidence),
    )
    windows = (
        (0, 2_000_000),
        (3_500_000, 4_500_000 if framing == "cuts-witness" else 5_500_000),
        (7_500_000, 9_500_000),
        (10_000_000, 12_000_000),
    )
    event_ids = tuple(event.event_id for event in events)
    explicit = [
        dict(runId="run", eventId=event_id, startUs=start, endUs=end)
        for event_id, (start, end) in zip(event_ids, windows, strict=True)
    ]
    report = plan_creation(
        brief("ad", 8, ("攀爬", "环形技能", "全免费")),
        candidates((timeline,), event_ids, None if framing == "default" else explicit),
        30,
    )
    variants = [row for row in report["plans"] if row["id"].startswith("ad-evidence")]
    if framing == "default":
        assert not variants
    else:
        assert [row["id"] for row in variants] == ["ad-evidence-hook", "ad-evidence-demo"]
        for row in variants:
            statuses = {topic["topic"]: topic["status"] for topic in row["topicCoverage"]}
            assert statuses == {
                "攀爬": "missing" if framing == "cuts-witness" else "source-matched",
                "环形技能": "source-matched",
                "全免费": "missing",
            }
        if framing == "usable":
            assert variants[0]["segments"][0]["eventId"] != variants[1]["segments"][0]["eventId"]
            for row in variants:
                proof = {(s["startUs"], s["endUs"]) for s in row["segments"] if s.get("topicUses")}
                assert proof == {(3_500_000, 5_500_000), (7_500_000, 9_500_000)}
