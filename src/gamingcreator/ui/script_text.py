"""Literal clues from existing, prepared-only OCR. Never scan or infer a gameplay event."""

import re
from typing import Any

from gamingcreator.application.analysis_reliability import digest
from gamingcreator.application.screen_text_reports import (
    FRAME_TEXT_VERSION,
    BoundScreenTextFrame,
    bind_report_frames,
    check_frames_digest,
    read_screen_text_report,
)
from gamingcreator.application.storage import RunStatus
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.ui.frame_text import frame_text_cache_path, prepared_snapshot

_STALE = "已保存的画面文字、原片或采样帧无法核对，请检查素材后重新预览。"
_WITNESS = {
    "index",
    "runId",
    "sourceSha256",
    "frameId",
    "frameUs",
    "frameSha256",
    "reportSha256",
    "word",
}


def _hex(value: object, length: int = 64) -> bool:
    return (
        isinstance(value, str) and len(value) == length and bool(re.fullmatch("[a-f0-9]+", value))
    )


def _scope(ids: object) -> list[str]:
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 100
        or not all(_hex(key, 32) for key in ids)
        or sorted(set(ids)) != ids
    ):
        raise ValueError("画面文字的原片范围无效。")
    return ids


def _phrase(word: object) -> bool:
    return (
        isinstance(word, str)
        and 3 <= len(word) <= 64
        and word.isprintable()
        and word == word.strip()
        and any(c.isalpha() for c in word)
        and sum(c.isalnum() for c in word) >= 3
    )


def _contains(sentence: str, word: str) -> bool:
    # Do not mistake LEVEL 7 for LEVEL 70. Chinese does not require spaces.
    if word not in sentence:
        return False
    token = "[a-zA-Z0-9_]"
    start = f"(?<!{token})" if re.fullmatch(token, word[0]) else ""
    end = f"(?!{token})" if re.fullmatch(token, word[-1]) else ""
    return re.search(start + re.escape(word) + end, sentence) is not None


def _sentences(timing: dict[str, Any]) -> list[str]:
    return [span["text"] for span in timing["spans"] if span["text"].strip()]


def _collect(
    sentences: list[str],
    frame: BoundScreenTextFrame,
    frame_sha: str,
    report_sha: str,
    matches: list[dict[str, Any] | None],
    ambiguous: set[int],
) -> None:
    for line in frame.lines:
        if line.likely_text is not True or not _phrase(line.text):
            continue
        for index, text in enumerate(sentences):
            if index in ambiguous or not _contains(text, line.text):
                continue
            previous = matches[index]
            if previous:
                if (previous["runId"], previous["frameId"]) != (frame.run_id, frame.evidence_id):
                    ambiguous.add(index)
                    matches[index] = None
                continue
            matches[index] = {
                "index": index,
                "runId": frame.run_id,
                "sourceSha256": frame.source_sha256,
                "frameId": frame.evidence_id,
                "frameUs": frame.time_us,
                "frameSha256": frame_sha,
                "reportSha256": report_sha,
                "word": line.text,
            }


async def clues(
    jobs: Any, project: str, run_ids: list[str], narration: str, receipt: str
) -> dict[str, Any]:
    """Return at most one exact frame per cue, never the full OCR text or a local path."""
    ids = _scope(run_ids)
    root = jobs.project(project)
    sentences = _sentences(jobs.narration_timing(narration, project, receipt))
    if not 1 <= len(sentences) <= 100:
        raise ValueError("无法核对定稿分句。")
    store = await SqliteTimelineStore.open(root, read_only=True)
    try:
        runs = [await store.load_run(key) for key in ids]
    finally:
        await store.close()
    if len({run.asset.sha256 for run in runs}) != len(runs):
        raise ValueError("请重新选择不重复的原片。")
    sources = [(run.run_id, run.asset.sha256, run.status.value) for run in runs]
    reports: dict[str, str] = {}
    ambiguous: set[int] = set()
    matches: list[dict[str, Any] | None] = [None] * len(sentences)
    for key, source, status in sources:
        if status != RunStatus.PENDING.value:
            continue
        path = frame_text_cache_path(jobs.repository, root, key, prepared=True)
        if not path.exists() and not path.with_name(path.name + ".sha256").exists():
            continue
        snapshot = await prepared_snapshot(root, key)
        read = read_screen_text_report(path)
        report = read.report
        saved = [(image, instant) for image, instant, _ in snapshot.images]
        if (
            not read.ok
            or report is None
            or not report.content_verified
            or not read.report_sha256
            or read.prepared_media_sha256 != snapshot.proof
            or report.run_id != key
            or report.schema_version != FRAME_TEXT_VERSION
            or report.source_sha256 != snapshot.source_sha256
            or snapshot.source_sha256 != source
            or report.duration_us != snapshot.duration_us
            or not check_frames_digest(report, saved).ok
            or any(frame.evidence_id is not None for frame in report.frames)
        ):
            raise AppError("script.text_changed", _STALE, ExitCode.INPUT)
        frames = bind_report_frames(report, saved)
        if len(frames) != len(report.frames):
            raise AppError("script.text_changed", _STALE, ExitCode.INPUT)
        reports[key] = read.report_sha256
        hashes = {image: sha for image, _, sha in snapshot.images}
        for frame in frames:
            _collect(
                sentences, frame, hashes[frame.evidence_id], read.report_sha256, matches, ambiguous
            )
    return {
        "schemaVersion": "script-text-clues-v1",
        "project": project,
        "runIds": ids,
        "narration": narration,
        "receipt": receipt,
        "digest": digest([project, sources, narration, receipt, reports, matches]),
        "matches": matches,
        "ambiguous": len(ambiguous),
        "reports": len(reports),
    }


def validate_history(
    claim: dict[str, Any], clips: list[dict[str, Any]], timing: dict[str, Any]
) -> None:
    """Plan + request receipts protect the historical copy, independently of replaceable OCR caches."""
    expected = [i for i, method in enumerate(claim["methods"]) if method == "screenText"]
    if not expected and "screenText" not in claim:
        return
    saved = claim.get("screenText")
    if (
        not expected
        or not isinstance(saved, dict)
        or set(saved) != {"runIds", "digest", "witnesses"}
        or not _hex(saved["digest"])
        or not isinstance(saved["witnesses"], list)
        or len(saved["witnesses"]) != len(expected)
    ):
        raise ValueError(_STALE)
    scope = _scope(saved["runIds"])
    if any(clip["runId"] not in scope for clip in clips):
        raise ValueError(_STALE)
    sentences = _sentences(timing)
    for index, hit in zip(expected, saved["witnesses"], strict=True):
        clip = clips[index]
        if (
            not isinstance(hit, dict)
            or set(hit) != _WITNESS
            or type(hit["index"]) is not int
            or hit["index"] != index
            or index >= len(sentences)
            or hit["runId"] not in scope
            or hit["runId"] != clip["runId"]
            or hit["sourceSha256"] != clip["sourceSha256"]
            or not isinstance(hit["frameId"], str)
            or not hit["frameId"]
            or type(hit["frameUs"]) is not int
            or not clip["startUs"] <= hit["frameUs"] < clip["endUs"]
            or not _hex(hit["frameSha256"])
            or not _hex(hit["reportSha256"])
            or not _phrase(hit["word"])
            or not _contains(sentences[index], hit["word"])
        ):
            raise ValueError(_STALE)


async def recheck(jobs: Any, project: str, claim: dict[str, Any]) -> None:
    saved = claim["screenText"]
    current = await clues(
        jobs,
        project,
        saved["runIds"],
        claim["narrationAssetJobId"],
        claim["narrationReceiptSha256"],
    )
    if saved["digest"] != current["digest"] or any(
        current["matches"][hit["index"]] != hit for hit in saved["witnesses"]
    ):
        raise ValueError(_STALE)
