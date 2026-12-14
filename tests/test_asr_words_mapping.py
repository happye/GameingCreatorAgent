"""E16：复用已有逐词解析和剪辑映射，只有核对过的 sidecar 才进入词级映射。"""

from __future__ import annotations

import asyncio
from fractions import Fraction

from test_asr_audio import DURATION_US
from test_asr_models import MODEL
from test_asr_word_timing import clip
from test_asr_words_cli import FakeWords, _seed

from gamingcreator.application.asr_word_timing import AsrWord, map_words_to_edit_timeline
from gamingcreator.application.creation_subtitles import export_subtitle_tracks, present_subtitles
from gamingcreator.application.rendering import RenderClip, RenderPlan
from gamingcreator.domain.creation_subtitles import SubtitleCue, serialize_srt
from gamingcreator.domain.time import SourceRange
from gamingcreator.infrastructure.asr_words import load_trusted_asr_words, transcribe_project_words


def test_untrusted_or_incomplete_inputs_stay_on_segment_clock():
    segment = SubtitleCue(Fraction(0), Fraction(1), "整段台词", "asr", 0)
    words = (AsrWord("a", SourceRange(0, 400_000, 10_000_000), "你好"),)
    plan = RenderPlan((clip(0, 1_000_000, 30),), 30)
    missing_sidecar = present_subtitles((segment,), words=words, sidecar_available=False, plan=plan)
    missing_plan = present_subtitles((segment,), words=words, sidecar_available=True)
    empty = present_subtitles((segment,), words=(), sidecar_available=True, plan=plan)
    for presentation in (missing_sidecar, missing_plan, empty):
        assert presentation.source == "segment"
        assert presentation.word_highlights is False
        assert presentation.cues == (segment,)
        assert serialize_srt(presentation.cues) == serialize_srt((segment,))


def test_trusted_words_reuse_existing_edit_timeline_mapping():
    words = (
        AsrWord("a", SourceRange(0, 400_000, 10_000_000), "你好"),
        AsrWord("a", SourceRange(400_000, 1_000_000, 10_000_000), "世界"),
    )
    plan = RenderPlan((clip(0, 1_000_000, 30), clip(2_000_000, 3_000_000, 30)), 30)
    segment = SubtitleCue(Fraction(0), Fraction(1), "你好世界", "asr", 0)
    presentation = present_subtitles((segment,), words=words, sidecar_available=True, plan=plan)
    expected = map_words_to_edit_timeline(plan, words)
    assert presentation.source == "words"
    assert presentation.word_highlights is True
    assert presentation.cues == expected
    assert [(cue.text, cue.start, cue.end, cue.uncertainty) for cue in presentation.cues] == [
        ("你好", Fraction(0), Fraction(2, 5), "asr-word"),
        ("世界", Fraction(2, 5), Fraction(1), "asr-word"),
    ]
    assert presentation.cues != (segment,)


def test_only_verified_sidecar_loads_words_for_mapping(tmp_path):
    repository, project, bundle = _seed(tmp_path)
    summary = asyncio.run(
        transcribe_project_words(project, "run-1", MODEL, repository, provider=FakeWords())
    )
    trusted = asyncio.run(load_trusted_asr_words(project, "run-1", summary.result_hash))
    missing = asyncio.run(load_trusted_asr_words(project, "run-1", "a" * 64))
    assert trusted is not None
    assert [word.text for word in trusted] == ["你好"]
    assert all(word.media_id == bundle.asset.media_id for word in trusted)
    assert missing is None
    plan = RenderPlan(
        (
            RenderClip(
                bundle.asset,
                SourceRange(0, DURATION_US, DURATION_US),
                30,
            ),
        ),
        30,
    )
    segment = SubtitleCue(Fraction(0), Fraction(1), "整段", "asr", 0)
    trusted_view = present_subtitles((segment,), words=trusted, sidecar_available=True, plan=plan)
    untrusted_view = present_subtitles(
        (segment,), words=trusted, sidecar_available=False, plan=plan
    )
    assert trusted_view.cues == map_words_to_edit_timeline(plan, trusted)
    assert trusted_view.source == "words"
    assert untrusted_view.cues == (segment,)
    assert untrusted_view.source == "segment"


def test_word_timing_replaces_only_the_covered_sentence_in_one_clip():
    plan = RenderPlan((clip(0, 3_000_000, 90),), 30)
    first = SubtitleCue(Fraction(0), Fraction(1), "第一句话", "asr", 0)
    next_sentence = SubtitleCue(Fraction(3, 2), Fraction(5, 2), "第二句话", "asr", 0)
    narration = SubtitleCue(Fraction(0), Fraction(1, 2), "旁白", "narration")
    words = (
        AsrWord("a", SourceRange(0, 400_000, 10_000_000), "第一"),
        AsrWord("a", SourceRange(400_000, 1_000_000, 10_000_000), "句话"),
    )
    segments = first, next_sentence, narration
    sidecar, burn = export_subtitle_tracks(iter(segments), words, sidecar_available=True, plan=plan)
    assert sidecar == segments
    assert burn is not None
    assert [cue.text for cue in burn] == ["第一", "旁白", "句话", "第二句话"]
    assert burn[-1] == next_sentence
    assert burn[1] == narration
    assert serialize_srt(sidecar) == serialize_srt(segments)


def test_touching_words_cannot_displace_adjacent_segments_or_other_clips():
    plan = RenderPlan((clip(0, 3_000_000, 90), clip(0, 3_000_000, 90, "b")), 30, (0, 15))
    left = SubtitleCue(Fraction(0), Fraction(1), "左", "asr", 0)
    right = SubtitleCue(Fraction(2), Fraction(3), "右", "asr", 0)
    other = SubtitleCue(Fraction(5, 2), Fraction(3), "转场另一轨", "asr", 1)
    words = (
        AsrWord("a", SourceRange(1_000_000, 2_000_000, 10_000_000), "中"),
        AsrWord("b", SourceRange(0, 500_000, 10_000_000), "另一轨"),
    )
    presented = present_subtitles((other, left, right), words, sidecar_available=True, plan=plan)
    assert [cue.text for cue in presented.cues] == ["左", "中", "右", "另一轨"]
    assert left in presented.cues and right in presented.cues
