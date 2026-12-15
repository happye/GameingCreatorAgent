"""Live mode reserves precisely the connected observations of each utterance."""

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
