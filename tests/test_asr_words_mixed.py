"""P029: verified words and whole-sentence fallbacks on the same edit."""

import asyncio
import hashlib
import json
from fractions import Fraction as F

import pytest
from test_asr_word_timing import clip
from test_asr_words_cli import MODEL, FakeWords, _seed

from gamingcreator.application.asr_word_timing import AsrSentenceFallback, AsrWord
from gamingcreator.application.creation_subtitles import export_subtitle_tracks, present_subtitles
from gamingcreator.application.rendering import RenderPlan
from gamingcreator.domain.creation_subtitles import SubtitleCue
from gamingcreator.domain.errors import AppError
from gamingcreator.domain.time import SourceRange
from gamingcreator.infrastructure.asr_words import (
    bound_clip_speech,
    load_asr_words_projection,
    load_trusted_asr_words,
    transcribe_project_words,
)
from gamingcreator.infrastructure.asr_words_sidecar import encode_words_receipt
from gamingcreator.infrastructure.ffmpeg_render import burn_events


def _published(tmp_path):
    repository, project, _ = _seed(tmp_path)
    rows = (
        AsrWord("media", SourceRange(0, 500000, 1000000), "你好"),
        AsrSentenceFallback("media", SourceRange(500000, 1000000, 1000000), "这一句不拆分"),
    )
    provider = FakeWords(rows)

    def recognize():
        return asyncio.run(
            transcribe_project_words(project, "run-1", MODEL, repository, provider=provider)
        )

    result = recognize()
    reused = recognize()
    assert reused.reused and provider.calls == 1 and result.result_hash == reused.result_hash
    for item in (result, reused):
        assert item.word_count == 1 and item.to_json()["fallbackSegmentCount"] == 1
    projection = asyncio.run(load_asr_words_projection(project, "run-1", result.result_hash))
    assert projection["schemaVersion"] == "asr-words-http-v2"
    assert projection["fallbackSegments"][0]["text"] == rows[1].text
    assert (
        asyncio.run(load_trusted_asr_words(project, "run-1", result.result_hash, strict=True))
        == rows
    )
    return project, result.result_directory


@pytest.mark.parametrize(
    "damage",
    ["duplicate", "reason", "time", "words", "span", "overlap", "extra", "version", "hash"],
)
def test_mixed_sidecar_requires_verified_nonoverlapping_whole_rows(tmp_path, damage):
    project, directory = _published(tmp_path)
    path = directory / "words.json"
    document = json.loads(path.read_bytes())
    row = document["fallbackSegments"][0]
    if damage == "reason":
        row["reason"] = "guessed"
    if damage == "time":
        row["startUs"] = True
    if damage == "words":
        document["words"] = []
    if damage == "span":
        row["endUs"] = 1000001
    if damage == "overlap":
        row["startUs"] = 499999
    if damage == "extra":
        row["words"] = []
    if damage == "version":
        document["schemaVersion"] = "asr-words-v1"
    payload = json.dumps(document).encode()
    if damage == "duplicate":
        payload = payload.replace(b'"startUs": 500000', b'"startUs": 1, "startUs": 500000')
    digest = hashlib.sha256(payload).hexdigest()
    path.write_bytes(payload)
    (directory / "receipt.json").write_bytes(encode_words_receipt(digest))
    directory.rename(directory.parent / digest)
    if damage == "hash":
        (directory.parent / digest / "words.json").write_bytes(payload + b" ")
    with pytest.raises(AppError):
        asyncio.run(load_trusted_asr_words(project, "run-1", digest, strict=True))


def _speech():
    return (
        AsrWord("a", SourceRange(0, 500000, 10000000), "词"),
        AsrSentenceFallback("a", SourceRange(500000, 2000000, 10000000), "原整句"),
    )


def test_mixed_respects_run_and_explicit_overrides_even_if_media_repeated():
    plan = RenderPlan((clip(0, 2000000, 60),) * 3, 30)
    rows = _speech()
    with pytest.raises(AppError, match="不属于"):
        bound_clip_speech(plan, rows, "other", ("run", "run", "run"))
    with pytest.raises(AppError, match="不属于"):
        bound_clip_speech(plan, None, "other", ("run", "run", "run"))
    per_clip = bound_clip_speech(plan, rows, "run", ("run", "other", "run"))
    result = present_subtitles(
        (), rows, plan=plan, sidecar_available=True, per_clip=per_clip, reserved_clip_indexes=[2]
    )
    assert result.source == "mixed" and result.word_highlights
    assert [(cue.clip_index, cue.text) for cue in result.cues] == [(0, "词"), (0, "原整句")]


def test_only_fallback_in_cut_no_srt_or_fake_words():
    plan = RenderPlan((clip(500000, 2000000, 45),), 30)
    rows = _speech()
    shown = present_subtitles((), rows, sidecar_available=True, plan=plan)
    assert shown.custom_burn and not shown.word_highlights and shown.source == "fallback"
    sidecar, burned = export_subtitle_tracks((), rows, sidecar_available=True, plan=plan)
    assert sidecar == () and tuple(burn_events(burned, (30, 45))) == ((F(0), F(3, 2), "原整句", 0),)
    manual = SubtitleCue(F(0), F(3, 2), "自写", "user-written", 0)
    assert export_subtitle_tracks((manual,), rows, sidecar_available=True, plan=plan) == (
        (manual,),
        None,
    )


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (0, 2000, [(0, 2000, "现有字幕")]),
        (0, 501, [(0, 500, "词"), (500, 2000, "原整句")]),
        (510, 520, [(0, 500, "词"), (500, 2000, "原整句")]),
        (300, 800, [(300, 800, "现有字幕"), (800, 2000, "原整句")]),
        (
            900,
            1300,
            [(0, 500, "词"), (500, 900, "原整句"), (900, 1300, "现有字幕"), (1300, 2000, "原整句")],
        ),
    ],
)
def test_mixed_cover_only_shared_visible_frames(start, end, expected):
    plan = RenderPlan((clip(0, 2000000, 60),), 30)
    original = (SubtitleCue(F(start, 1000), F(end, 1000), "现有字幕", None, 0),)
    saved, burned = export_subtitle_tracks(original, _speech(), sidecar_available=True, plan=plan)
    assert saved == original
    actual = list(burn_events(burned or saved, (30, 60)))
    assert [(int(a * 100) * 10, int(b * 100) * 10, text) for a, b, text, _ in actual] == expected


def test_invisible_word_does_not_suppress_visible_segment():
    original = (SubtitleCue(F(0), F(1), "整句", None, 0),)
    plan = RenderPlan((clip(0, 1000000, 30),), 30)
    rows = (AsrWord("a", SourceRange(10000, 20000, 10000000), "短"),)
    assert export_subtitle_tracks(original, rows, sidecar_available=True, plan=plan) == (
        original,
        None,
    )
