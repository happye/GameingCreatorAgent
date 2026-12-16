"""Live mode reserves precisely the connected observations of each utterance."""

from dataclasses import replace

import pytest
from test_creation_modes import brief, material, plan

from gamingcreator.application.creative_planner import plan_creation
from gamingcreator.domain.models import TranscriptSegment
from gamingcreator.domain.time import SourceRange


def _live(seconds, facts, intervals, fps=30):
    clips = material([[fact] for fact in facts])
    speech = tuple(
        TranscriptSegment(
            "media", SourceRange(start * 1_000_000, end * 1_000_000, 120_000_000), text
        )
        for start, end, text in intervals
    )
    report = plan_creation(
        brief("live_cut", duration=seconds), clips, fps, transcripts={"run": speech}
    )
    return plan(report, "live-cut")


@pytest.mark.parametrize("fps", [24, 30, 60])
@pytest.mark.parametrize("index", [0, 1])
def test_speech_fits_without_its_non_speaking_neighbor(index, fps):
    start = index * 4
    selected = _live(4, ["开场", "行走", "后景"], [(start, start + 4, "完整的一句")], fps)
    assert selected["ready"]
    assert [(s["eventId"], s["outputFrames"]) for s in selected["segments"]] == [
        (f"e{index}", 4 * fps)
    ]
    assert selected["segments"][0]["role"] == "实况1 · 优先保留原声"
    assert not any("整段对话" in note for note in selected["advisories"])


def test_consecutive_independent_utterances_can_be_selected_separately():
    selected = _live(4, ["等待", "站立"], [(0, 4, "前一句"), (4, 8, "后一句")])
    assert len(selected["segments"]) == 1
    assert selected["segments"][0]["outputFrames"] == 120
    assert any("整段对话" in note for note in selected["advisories"])


def test_connected_utterances_cannot_be_cut_to_fit_a_short_brief():
    speech = [(5, 10, "跨镜甲"), (11, 15, "跨镜乙")]
    facts = ["进场", "画面甲", "画面乙", "画面丙", "退场"]
    short = _live(8, facts, speech)
    assert [s["eventId"] for s in short["segments"]] == ["e0", "e4"]
    assert any("整段对话" in note for note in short["advisories"])
    entire = _live(12, facts, speech)
    assert [s["eventId"] for s in entire["segments"]] == ["e1", "e2", "e3"]
    assert all(s["outputFrames"] == 120 for s in entire["segments"])


def test_speech_alone_over_budget_still_refuses_an_incomplete_utterance():
    selected = _live(4, ["镜一", "镜二"], [(3, 6, "跨镜")])
    assert not selected["ready"] and selected["segments"] == []
    assert any("整段对话" in note for note in selected["advisories"])


def test_transcript_beats_inferred_reaction_and_blank_text():
    selected = _live(4, ["主播欢呼", "镜二", "镜三"], [(0, 8, "  "), (8, 12, "后半句")])
    assert [s["eventId"] for s in selected["segments"]] == ["e2"]


@pytest.mark.parametrize("fps", [24, 30, 60])
@pytest.mark.parametrize("seconds", [2, 4, 12])
def test_whole_utterance_can_fit_inside_a_long_observation(fps, seconds):
    (clip,) = material([["与队友交谈"]])
    clip = replace(
        clip,
        event=replace(clip.event, source_range=SourceRange(0, 12_000_000, 120_000_000)),
    )
    speech = TranscriptSegment(
        "media", SourceRange(5_000_000, 8_000_000, 120_000_000), "门开了，一起进去。"
    )
    chosen = plan(
        plan_creation(
            brief("live_cut", duration=seconds), (clip,), fps, transcripts={"run": (speech,)}
        ),
        "live-cut",
    )
    if seconds == 2:
        assert not chosen["ready"] and not chosen["segments"]
        assert any("整段对话" in note for note in chosen["advisories"])
    else:
        assert chosen["ready"] and not chosen["gaps"]
        (shot,) = chosen["segments"]
        assert (shot["startUs"], shot["endUs"]) == (
            (4_500_000, 8_500_000) if seconds == 4 else (0, 12_000_000)
        )
        assert shot["outputFrames"] == seconds * fps
        assert shot["role"] == "实况1 · 优先保留原声"
        assert not any("整段对话" in note for note in chosen["advisories"])


@pytest.mark.parametrize("source", ["trimmed", "other-run", "no-timing"])
def test_long_observation_never_trims_based_on_missing_or_partial_utterance(source):
    (clip,) = material([["与队友交谈"]])
    clip = replace(
        clip,
        event=replace(clip.event, source_range=SourceRange(0, 12_000_000, 120_000_000)),
    )
    speech = TranscriptSegment(
        "media", SourceRange(5_000_000, 8_000_000, 120_000_000), "门开了，一起进去。"
    )
    if source == "trimmed":
        clip = replace(clip, source_range=SourceRange(6_000_000, 12_000_000, 120_000_000))
    transcripts = (
        {} if source == "no-timing" else {"other" if source == "other-run" else "run": (speech,)}
    )
    chosen = plan(
        plan_creation(brief("live_cut", duration=4), (clip,), 30, transcripts=transcripts),
        "live-cut",
    )
    assert not chosen["ready"] and not chosen["segments"]


def test_trim_stops_before_next_utterance_outside_selected_range():
    (clip,) = material([["与队友交谈"]])
    clip = replace(
        clip,
        event=replace(clip.event, source_range=SourceRange(0, 12_000_000, 120_000_000)),
        source_range=SourceRange(0, 8_000_000, 120_000_000),
    )
    speech = (
        TranscriptSegment("media", SourceRange(5_000_000, 8_000_000, 120_000_000), "先进门。"),
        TranscriptSegment("media", SourceRange(8_000_000, 9_000_000, 120_000_000), "停一下。"),
    )
    chosen = plan(
        plan_creation(brief("live_cut", duration=4), (clip,), 30, transcripts={"run": speech}),
        "live-cut",
    )
    (shot,) = chosen["segments"]
    assert (shot["startUs"], shot["endUs"], shot["outputFrames"]) == (4_000_000, 8_000_000, 120)


@pytest.mark.parametrize("later_speech", [True, False])
def test_whole_speech_before_cropping_then_ordinary_footage(later_speech):
    names = ("进场时的对话", "开门", "结算")
    ranges = ((0, 8_000_000), (8_000_000, 10_000_000), (10_000_000, 12_000_000))
    clips = tuple(
        replace(clip, event=replace(clip.event, source_range=SourceRange(start, end, 120_000_000)))
        for clip, (start, end) in zip(material([[name] for name in names]), ranges, strict=True)
    )
    speech = (
        TranscriptSegment("media", SourceRange(4_000_000, 7_000_000, 120_000_000), "先等等我。"),
        TranscriptSegment("media", SourceRange(8_200_000, 11_800_000, 120_000_000), "现在通过了。"),
    )
    chosen = plan(
        plan_creation(
            brief("live_cut", duration=4),
            clips,
            30,
            transcripts={"run": speech if later_speech else speech[:1]},
        ),
        "live-cut",
    )
    assert [(shot["eventId"], shot["startUs"], shot["endUs"]) for shot in chosen["segments"]] == (
        [("e1", 8_000_000, 10_000_000), ("e2", 10_000_000, 12_000_000)]
        if later_speech
        else [("e0", 3_500_000, 7_500_000)]
    )
