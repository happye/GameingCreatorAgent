"""E21：Studio 逐词高亮预览只读已核对结果，关闭回到段级，不改手写字幕。"""
# ruff: noqa: F811

from __future__ import annotations

from fractions import Fraction

import pytest
from test_asr_word_timing import clip
from test_clip_replacement_jobs import replacements  # noqa: F401
from test_creation_jobs import service  # noqa: F401
from test_creation_revision_jobs import revisions  # noqa: F401

from gamingcreator.application.asr_word_timing import AsrWord
from gamingcreator.application.creation_subtitles import present_subtitles
from gamingcreator.application.rendering import RenderPlan
from gamingcreator.domain.creation_subtitles import SubtitleCue
from gamingcreator.domain.time import SourceRange
from gamingcreator.ui.subtitle_preview import preview


def test_present_subtitles_keeps_handwritten_and_reserved_clips():
    words = (
        AsrWord("a", SourceRange(0, 400_000, 10_000_000), "你好"),
        AsrWord("a", SourceRange(400_000, 1_000_000, 10_000_000), "世界"),
    )
    plan = RenderPlan((clip(0, 1_000_000, 30), clip(0, 1_000_000, 30)), 30)
    handwritten = SubtitleCue(Fraction(0), Fraction(1), "手写台词", "user-written", 0)
    automatic = SubtitleCue(Fraction(1), Fraction(2), "自动段", "asr", 1)
    presented = present_subtitles(
        (handwritten, automatic), words=words, sidecar_available=True, plan=plan
    )
    assert presented.word_highlights is True
    assert presented.source == "words"
    assert any(
        cue.text == "手写台词" and cue.uncertainty == "user-written" and cue.clip_index == 0
        for cue in presented.cues
    )
    assert [cue.text for cue in presented.cues if cue.clip_index == 0] == ["手写台词"]
    assert [cue.text for cue in presented.cues if cue.clip_index == 1] == ["你好", "世界"]
    suppressed = present_subtitles(
        (handwritten,),
        words=words,
        sidecar_available=True,
        plan=plan,
        reserved_clip_indexes=(0, 1),
    )
    assert suppressed.source == "segment"
    assert suppressed.word_highlights is False
    assert [cue.text for cue in suppressed.cues] == ["手写台词"]


def _payload(jobs, root, **extra):
    editor = jobs.edit(root, "hook-first")
    payload = {k: editor[k] for k in ("parentJobId", "planId", "expectedParentReceiptSha256")}
    payload.update(
        projectId=jobs.read(jobs.directory(root) / "status.json")["projectId"],
        subtitleMode="sidecar",
        clips=[{k: c[k] for k in ("clipId", "startUs", "outputFrames")} for c in editor["clips"]],
        subtitleOverrides=[{"clipId": editor["clips"][0]["clipId"], "text": "手写台词"}],
    )
    payload.update(extra)
    return payload, editor


@pytest.mark.parametrize("mode, enabled", [("burn", False), ("sidecar", False), ("sidecar", True)])
def test_segment_preview_skips_loader(revisions, monkeypatch, mode, enabled):
    jobs, root, _ = revisions
    payload, _ = _payload(
        jobs,
        root,
        subtitleMode=mode,
        wordHighlights=enabled,
        asrWords={"runId": "run-1", "resultHash": "a" * 64},
    )
    calls = []

    async def forbidden(project, run_id, result_hash, *, strict=False):
        calls.append((run_id, result_hash))
        raise AssertionError("段级预览不得去读词级结果")

    monkeypatch.setattr("gamingcreator.infrastructure.asr_words.load_trusted_asr_words", forbidden)
    before = {str(path): path.read_bytes() for path in jobs.repository.rglob("*") if path.is_file()}
    result = preview(jobs, payload)
    assert result["subtitleSource"] == "segment"
    assert result["wordHighlights"] is False
    assert "手写台词" in [cue["text"] for cue in result["cues"]]
    assert calls == []
    after = {str(path): path.read_bytes() for path in jobs.repository.rglob("*") if path.is_file()}
    assert after == before


def test_preview_toggle_on_maps_trusted_words_and_keeps_handwritten(revisions, monkeypatch):
    from gamingcreator.application.creation_editing import validate_revision
    from gamingcreator.application.edit_decision import select_edit_decision
    from gamingcreator.ui.revision_jobs import load_chain, prepare_revision

    jobs, root, _ = revisions
    payload, editor = _payload(jobs, root, subtitleMode="burn")
    payload["wordHighlights"] = True
    run_id = editor["clips"][1]["runId"]
    payload["asrWords"] = {"runId": run_id, "resultHash": "b" * 64}
    chain = load_chain(jobs, payload["parentJobId"], payload["planId"], read_only=True)
    revised, _ = prepare_revision(jobs, payload, chain)
    plan = validate_revision(
        select_edit_decision(chain.report, chain.plan_id),
        chain.report,
        chain.edl,
        revised,
        chain.timelines,
        chain.root_sha,
    )
    second = plan.clips[1]
    start, end = second.source_range.start_us, second.source_range.end_us
    mid = start + (end - start) // 2
    trusted = (
        AsrWord(second.asset.media_id, SourceRange(start, mid, second.asset.duration_us), "词一"),
        AsrWord(second.asset.media_id, SourceRange(mid, end, second.asset.duration_us), "词二"),
    )
    seen = []

    async def load(project, run_id, result_hash, *, strict=False):
        seen.append((run_id, result_hash, project))
        return trusted

    monkeypatch.setattr("gamingcreator.infrastructure.asr_words.load_trusted_asr_words", load)
    before = {str(path): path.read_bytes() for path in jobs.repository.rglob("*") if path.is_file()}
    result = preview(jobs, payload)
    assert seen == [(run_id, "b" * 64, jobs.project(payload["projectId"]))]
    assert result["subtitleSource"] == "words"
    assert result["wordHighlights"] is True
    texts = [cue["text"] for cue in result["cues"]]
    assert "手写台词" in texts
    assert "词一" in texts and "词二" in texts
    first_id = editor["clips"][0]["clipId"]
    assert all(cue["text"] != "词一" or cue.get("clipId") != first_id for cue in result["cues"])
    word_cues = [cue for cue in result["cues"] if cue["text"] in {"词一", "词二"}]
    # 烧入模式按厘秒量化；时间必须落在第二段输出时钟上，而不是源微秒原值。
    second_start = word_cues[0]["startUs"]
    assert word_cues[0]["endUs"] > word_cues[0]["startUs"]
    assert word_cues[1]["startUs"] == word_cues[0]["endUs"]
    assert second_start >= 0
    # 关闭后即使仍带着同一份绑定，也回到段级。
    closed = preview(jobs, {**payload, "wordHighlights": False})
    assert closed["subtitleSource"] == "segment"
    assert closed["wordHighlights"] is False
    assert "手写台词" in [cue["text"] for cue in closed["cues"]]
    assert "词一" not in [cue["text"] for cue in closed["cues"]]
    after = {str(path): path.read_bytes() for path in jobs.repository.rglob("*") if path.is_file()}
    assert after == before


@pytest.mark.parametrize("mode", ["burn", "sidecar"])
def test_preview_missing_or_invalid_binding_stays_on_segments(revisions, monkeypatch, mode):
    jobs, root, _ = revisions
    payload, _ = _payload(
        jobs,
        root,
        subtitleMode=mode,
        wordHighlights=True,
        asrWords={"runId": "run-1", "resultHash": "c" * 64},
    )

    async def missing(project, run_id, result_hash, *, strict=False):
        return None

    monkeypatch.setattr("gamingcreator.infrastructure.asr_words.load_trusted_asr_words", missing)
    result = preview(jobs, payload)
    assert result["subtitleSource"] == "segment"
    assert result["wordHighlights"] is False
    assert "手写台词" in [cue["text"] for cue in result["cues"]]
    with pytest.raises(ValueError, match="Expected draft subtitle preview fields"):
        preview(
            jobs,
            {**payload, "asrWords": {"runId": "run-1", "resultHash": "c" * 64, "newest": True}},
        )
    with pytest.raises(ValueError, match="Expected draft subtitle preview fields"):
        preview(jobs, {**payload, "wordHighlights": "yes"})
    # 打开开关但没有绑定，不猜目录里最新的一份。
    unbound = preview(jobs, {k: v for k, v in payload.items() if k != "asrWords"})
    assert unbound["subtitleSource"] == "segment"
    assert unbound["wordHighlights"] is False


@pytest.mark.parametrize("text", ["", "替换后手写台词"])
@pytest.mark.parametrize("mode", ["sidecar", "burn"])
def test_replacement_override_stays_reserved_with_trusted_words(
    replacements, monkeypatch, text, mode
):
    from test_clip_replacement_jobs import replacement_request

    from gamingcreator.application.creation_replacements import validate_revision_v4
    from gamingcreator.ui.replacement_jobs import manifest_for_chain
    from gamingcreator.ui.revision_jobs import load_chain, prepare_revision

    jobs, root, _ = replacements
    payload = replacement_request(jobs, root)
    payload.pop("requestId")
    target = payload["clips"][0]["clipId"]
    payload.update(
        projectId="artifacts/project",
        subtitleMode=mode,
        wordHighlights=True,
        asrWords={"runId": "B", "resultHash": "b" * 64},
        subtitleOverrides=[{"clipId": target, "text": text}],
    )
    chain = load_chain(jobs, root, payload["planId"], read_only=True)
    revised, manifest = prepare_revision(jobs, payload, chain)
    _, timelines = manifest_for_chain(jobs, chain)
    plan = validate_revision_v4(
        chain.edl,
        revised,
        chain.root_sha,
        chain.digest,
        payload["clips"],
        payload["replacements"],
        manifest,
        timelines,
    )
    trusted = tuple(
        AsrWord(
            c.asset.media_id,
            SourceRange(c.source_range.start_us, c.source_range.end_us, c.asset.duration_us),
            f"自动词{i}",
        )
        for i, c in enumerate(plan.clips)
    )
    calls = []

    async def load(project, run_id, result_hash, *, strict=False):
        assert strict
        calls.append((project, run_id, result_hash))
        return tuple(
            word
            for word, row in zip(trusted, revised["segments"], strict=True)
            if row["runId"] == run_id
        )

    monkeypatch.setattr("gamingcreator.infrastructure.asr_words.load_trusted_asr_words", load)
    before = {str(p): p.read_bytes() for p in jobs.repository.rglob("*") if p.is_file()}
    automatic = preview(jobs, {**payload, "subtitleOverrides": []})
    burn = mode == "burn"
    assert (
        any(cue["clipId"] == target and cue["text"] == "自动词0" for cue in automatic["cues"])
        is burn
    )
    if not burn:
        assert automatic == preview(
            jobs, {**payload, "subtitleOverrides": [], "wordHighlights": False}
        )
    result = preview(jobs, payload)
    assert result["wordHighlights"] is False
    assert [cue["text"] for cue in result["cues"] if cue.get("clipId") == target] == (
        [text] if text else []
    )
    assert not any(cue["text"].startswith("自动词") for cue in result["cues"])
    original = revised["segments"][1]["runId"]
    other = preview(jobs, {**payload, "asrWords": {"runId": original, "resultHash": "c" * 64}})
    assert other["wordHighlights"] is burn
    assert any(cue["text"].startswith("自动词") for cue in other["cues"]) is burn
    assert all(cue.get("clipId") != target or cue["text"] == text for cue in other["cues"])
    project = jobs.project(payload["projectId"])
    expected = [(project, "B", "b" * 64)] * 2 + [(project, original, "c" * 64)] if burn else []
    assert calls == expected
    with pytest.raises(ValueError, match="identity is unknown"):
        preview(jobs, {**payload, "subtitleOverrides": [{"clipId": "unknown", "text": text}]})
    with pytest.raises(ValueError, match="manifest changed"):
        preview(jobs, {**payload, "candidateManifestSha256": "f" * 64})
    assert calls == expected
    assert before == {str(p): p.read_bytes() for p in jobs.repository.rglob("*") if p.is_file()}
