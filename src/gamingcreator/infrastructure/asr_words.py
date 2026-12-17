"""对已有项目任务做本机逐词识别，并发布独立的词级结果。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from gamingcreator.application.asr_word_timing import (
    AsrSentenceFallback,
    AsrWord,
    TimedSpeech,
    stitch_window_words,
)
from gamingcreator.application.creation_subtitles import SubtitlePresentation, present_subtitles
from gamingcreator.application.providers import (
    AsrRequest,
    CancellationContext,
    ProviderResult,
    ProviderStatus,
)
from gamingcreator.application.rendering import RenderPlan
from gamingcreator.domain.creation_subtitles import SubtitleCue
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.media import AudioEvidence, MediaAsset, MediaPreprocessingResult
from gamingcreator.infrastructure.asr_audio import (
    prepared_asr_audio_request,
    verify_prepared_asr_audio,
)
from gamingcreator.infrastructure.asr_models import select_installed_asr_settings
from gamingcreator.infrastructure.asr_words_sidecar import (
    WORD_LANGUAGES,
    WORDS_FILENAME,
    clock_digest,
    load_reusable_asr_words_sidecar,
    publish_asr_words_sidecar,
    valid_timings,
    words_payload_sha256,
)
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

SUMMARY_SCHEMA_VERSION = "asr-words-cli-v1"


class WordTranscriptProvider(Protocol):
    async def transcribe_words(
        self, request: AsrRequest, context: CancellationContext
    ) -> ProviderResult[tuple[TimedSpeech, ...]]: ...


@dataclass(frozen=True, slots=True)
class WordTranscriptionSummary:
    run_id: str
    media_id: str
    result_hash: str
    result_directory: Path
    word_count: int
    reused: bool
    model: str
    revision: str
    fallback_segment_count: int = 0
    requested_language: str | None = None

    def to_json(self) -> dict[str, object]:
        return {
            "schemaVersion": SUMMARY_SCHEMA_VERSION,
            "runId": self.run_id,
            "mediaId": self.media_id,
            "model": self.model,
            "revision": self.revision,
            "resultHash": self.result_hash,
            "resultPath": str(self.result_directory / WORDS_FILENAME),
            "wordCount": self.word_count,
            **({"requestedLanguage": self.requested_language} if self.requested_language else {}),
            **(
                {"fallbackSegmentCount": self.fallback_segment_count}
                if self.fallback_segment_count
                else {}
            ),
            "reused": self.reused,
        }


def _split_speech(
    output: tuple[TimedSpeech, ...], run_id: str
) -> tuple[tuple[AsrWord, ...], tuple[AsrSentenceFallback, ...]]:
    if any(type(w) not in (AsrWord, AsrSentenceFallback) for w in output):
        raise _damaged_words(run_id)
    measured = stitch_window_words((tuple(w for w in output if type(w) is AsrWord),))
    fallback = tuple(w for w in output if type(w) is AsrSentenceFallback)
    return measured, fallback


async def _prepared_bundle(
    project: Path, run_id: str, context: CancellationContext
) -> MediaPreprocessingResult:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        context.check_cancelled()
        try:
            return await store.load_media_bundle(run_id)
        except AppError as error:
            if error.code not in {"storage.stage_state", "storage.run_missing"}:
                raise
            raise AppError(
                "asr.run_missing",
                "找不到这个任务的已准备音频。",
                ExitCode.INPUT,
                run_id,
            ) from None
    except asyncio.CancelledError:
        raise AppError("asr.cancelled", "逐词识别已取消。", ExitCode.CANCELLED, run_id) from None
    finally:
        await store.close()


def _checked_output(
    result: ProviderResult[tuple[TimedSpeech, ...]], run_id: str
) -> tuple[TimedSpeech, ...]:
    if result.status == ProviderStatus.CANCELLED:
        code = result.error.code if result.error is not None else "asr.cancelled"
        raise AppError(code, "逐词识别已取消。", ExitCode.CANCELLED, run_id)
    if (
        result.status == ProviderStatus.FAILED
        and result.error is not None
        and result.error.code == "asr.timeout"
    ):
        raise AppError("asr.timeout", "逐词识别超时。", ExitCode.ENVIRONMENT, run_id)
    if result.status == ProviderStatus.FAILED or result.output is None:
        code = result.error.code if result.error is not None else "asr.failed"
        if code == "asr.words_incomplete":
            raise AppError(
                code,
                "部分词缺少有效起止时间，未保存本次逐词结果。可关闭逐词高亮，使用已有的整段字幕。",
                ExitCode.ENVIRONMENT,
                run_id,
            )
        if code == "environment.asr":
            raise _unavailable_words(run_id, "逐词识别目前不可用。")
        raise AppError(code, "逐词识别失败。", ExitCode.ENVIRONMENT, run_id)
    return result.output


async def transcribe_project_words(
    project: Path,
    run_id: str,
    model: str,
    repository: Path,
    *,
    provider: WordTranscriptProvider | None = None,
    context: CancellationContext | None = None,
    timeout_seconds: float = 600,
    language: str | None = None,
) -> WordTranscriptionSummary:
    if language is not None and language not in WORD_LANGUAGES:
        raise AppError("asr.language", "逐词识别语种无效。", ExitCode.INPUT, run_id)
    settings = select_installed_asr_settings(repository, model)
    if context is None:
        context = CancellationContext(run_id, timeout_seconds)
    elif context.run_id != run_id:
        raise AppError(
            "asr.run_identity",
            "取消范围必须指向这次识别任务。",
            ExitCode.INPUT,
            run_id,
        )
    bundle = await _prepared_bundle(project, run_id, context)
    try:
        request = prepared_asr_audio_request(run_id, bundle)
        if language is not None:
            request = replace(request, language=language)
        verify_prepared_asr_audio(request)
        asset = request.media_asset
        clock = request.audio_clock
        if request.audio_evidence is None or asset is None or clock is None:
            raise AppError(
                "asr.no_audio",
                "这个任务没有可用的原片准备音频。",
                ExitCode.INPUT,
                run_id,
            )
        existing = await _find_existing_words(
            project, run_id, asset, clock, settings.model_name, settings.model_revision, language
        )
        context.check_cancelled()
        if existing is not None:
            return existing
        if provider is None:
            from gamingcreator.infrastructure.local_asr import LocalAsrProvider

            provider = LocalAsrProvider(repository, settings)
        result = await provider.transcribe_words(request, context)
        output = _checked_output(result, run_id)
        context.check_cancelled()
        words, fallback = _split_speech(output, run_id)
        directory = publish_asr_words_sidecar(
            project,
            run_id=run_id,
            media_id=asset.media_id,
            source_sha256=asset.sha256,
            audio_sha256=clock.sha256,
            clock=clock,
            asset=asset,
            model=settings.model_name,
            revision=settings.model_revision,
            words=words,
            fallback_segments=fallback,
            requested_language=language,
            metadata=result.metadata,
            context=context,
        )
        payload = (directory / WORDS_FILENAME).read_bytes()
        return WordTranscriptionSummary(
            run_id,
            asset.media_id,
            words_payload_sha256(payload),
            directory,
            len(words),
            False,
            settings.model_name,
            settings.model_revision,
            len(fallback),
            language,
        )
    except asyncio.CancelledError:
        raise AppError("asr.cancelled", "逐词识别已取消。", ExitCode.CANCELLED, run_id) from None


async def _find_existing_words(
    project: Path,
    run_id: str,
    asset: MediaAsset,
    clock: AudioEvidence,
    model: str,
    revision: str,
    language: str | None,
) -> WordTranscriptionSummary | None:
    from gamingcreator.infrastructure.asr_words_sidecar import asr_words_directory, clock_digest

    root = asr_words_directory(project, run_id, "0" * 64).parent
    if not root.exists():
        return None
    empty = None
    for directory in sorted(root.iterdir()):
        if directory.name.startswith("."):
            continue
        document = await load_asr_words_projection(project, run_id, directory.name)
        # A legacy result has no hash-bound language. It is reusable only by legacy calls.
        if document.get("requestedLanguage") != language:
            continue
        if (document["model"], document["revision"]) != (model, revision):
            continue
        if (
            document["mediaId"] != asset.media_id
            or document["sourceSha256"] != asset.sha256
            or document["audioSha256"] != clock.sha256
            or document["clockDigest"] != clock_digest(clock, asset)
        ):
            raise _damaged_words(run_id)
        speech = _words_from_document(document, asset.media_id, asset.duration_us) or ()
        fallback_count = sum(type(item) is AsrSentenceFallback for item in speech)
        summary = WordTranscriptionSummary(
            run_id,
            asset.media_id,
            directory.name,
            directory,
            len(speech) - fallback_count,
            True,
            model,
            revision,
            fallback_count,
            language,
        )
        if speech:
            return summary
        empty = summary
    return empty


PROJECTION_SCHEMA_VERSION = "asr-words-http-v1"


def _missing_words(run_id: str) -> AppError:
    return AppError(
        "asr.words_not_found",
        "找不到这份已核对的词级结果。",
        ExitCode.INPUT,
        run_id,
    )


def _damaged_words(run_id: str) -> AppError:
    return AppError(
        "asr.words_damaged",
        "逐词结果已损坏，不能使用，也不会覆盖或重新生成。",
        ExitCode.INPUT,
        run_id,
    )


def _permission_words(run_id: str) -> AppError:
    return AppError(
        "asr.words_permission",
        "没有权限读取这份逐词结果。",
        ExitCode.INPUT,
        run_id,
    )


def _unavailable_words(run_id: str, message: str | None = None) -> AppError:
    return AppError(
        "environment.asr",
        message or "逐词识别目前不可用。",
        ExitCode.ENVIRONMENT,
        run_id,
    )


def _inspect_published_words(project: Path, run_id: str, result_hash: str) -> str:
    """Classify an on-disk sidecar: missing, damaged, permission, or present."""
    from gamingcreator.infrastructure.asr_words_sidecar import (
        WORDS_FILENAME,
        asr_words_directory,
        words_payload_sha256,
    )
    from gamingcreator.infrastructure.local_files import read_bounded

    try:
        directory = asr_words_directory(project, run_id, result_hash)
        path = directory / WORDS_FILENAME
        if not directory.is_dir() or not path.is_file():
            return "missing"
        payload = read_bounded(path)
        json.loads(payload.decode("utf-8"))
    except PermissionError:
        return "permission"
    except FileNotFoundError:
        return "missing"
    except AppError as error:
        if error.code == "asr.words_path":
            return "missing"
        return "damaged"
    except (OSError, UnicodeError, ValueError):
        return "damaged"
    if words_payload_sha256(payload) != result_hash:
        return "damaged"
    return "present"


def _published_document(project: Path, run_id: str, result_hash: str) -> dict[str, object]:
    from gamingcreator.infrastructure.asr_words_sidecar import WORDS_FILENAME, asr_words_directory
    from gamingcreator.infrastructure.local_files import read_bounded

    try:
        path = asr_words_directory(project, run_id, result_hash) / WORDS_FILENAME
    except AppError:
        raise
    try:
        exists = path.is_file()
    except PermissionError:
        raise _permission_words(run_id) from None
    if not exists:
        raise _missing_words(run_id)
    try:
        payload = read_bounded(path)
        document = json.loads(payload.decode("utf-8"))
    except PermissionError:
        raise _permission_words(run_id) from None
    except (AppError, OSError, UnicodeError, ValueError):
        raise _damaged_words(run_id) from None
    if words_payload_sha256(payload) != result_hash or not isinstance(document, dict):
        raise _damaged_words(run_id)
    model, revision = document.get("model"), document.get("revision")
    if (
        type(model) is not str
        or not model.strip()
        or type(revision) is not str
        or not revision.strip()
    ):
        raise _damaged_words(run_id)
    return document


async def load_asr_words_projection(
    project: Path, run_id: str, result_hash: str
) -> dict[str, object]:
    """从已发布的词级结果读取只读投影，不执行识别、不恢复任务。"""
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        try:
            bundle = await store.load_media_bundle(run_id)
        except AppError as error:
            if error.code not in {"storage.stage_state", "storage.run_missing"}:
                raise
            raise AppError(
                "asr.run_missing",
                "找不到这个任务的已准备音频。",
                ExitCode.INPUT,
                run_id,
            ) from None
        asset = bundle.asset
        clock = bundle.audio
        if asset is None or clock is None:
            raise _missing_words(run_id)
        verify_prepared_asr_audio(prepared_asr_audio_request(run_id, bundle))
        document = _published_document(project, run_id, result_hash)
        if not valid_timings(document, asset.duration_us):
            raise _damaged_words(run_id)
        model, revision = str(document["model"]), str(document["revision"])
        directory = load_reusable_asr_words_sidecar(
            project,
            run_id=run_id,
            media_id=asset.media_id,
            source_sha256=asset.sha256,
            audio_sha256=clock.sha256,
            clock=clock,
            asset=asset,
            model=model,
            revision=revision,
            result_hash=result_hash,
        )
        if directory is None:
            kind = _inspect_published_words(project, run_id, result_hash)
            if kind == "permission":
                raise _permission_words(run_id)
            if kind == "damaged":
                raise _damaged_words(run_id)
            raise _missing_words(run_id)
        mixed = "fallbackSegments" in document
        language = document.get("requestedLanguage")
        schema = "asr-words-http-v2" if mixed else PROJECTION_SCHEMA_VERSION
        return {
            "schemaVersion": "asr-words-http-v3" if language else schema,
            **({"requestedLanguage": language} if language else {}),
            **({"fallbackSegments": document["fallbackSegments"]} if mixed else {}),
            "runId": document["runId"],
            "mediaId": document["mediaId"],
            "sourceSha256": document["sourceSha256"],
            "audioSha256": document["audioSha256"],
            "clockDigest": document["clockDigest"],
            "model": document["model"],
            "revision": document["revision"],
            "resultHash": result_hash,
            "words": document["words"],
            "readOnly": True,
        }
    finally:
        await store.close()


def _words_from_document(
    document: dict[str, object], media_id: str, duration_us: int
) -> tuple[TimedSpeech, ...] | None:
    from gamingcreator.domain.time import SourceRange

    rows = document.get("words")
    if type(rows) is not list:
        raise _damaged_words(str(document.get("runId", "")))
    if not rows:
        return None
    words: list[TimedSpeech] = []
    for row in rows:
        if type(row) is not dict:
            raise _damaged_words(str(document.get("runId", "")))
        start, end, text = row.get("startUs"), row.get("endUs"), row.get("text")
        if (
            type(start) is not int
            or type(end) is not int
            or type(text) is not str
            or not text.strip()
        ):
            raise _damaged_words(str(document.get("runId", "")))
        if not 0 <= start < end <= duration_us:
            raise _damaged_words(str(document.get("runId", "")))
        words.append(AsrWord(media_id, SourceRange(start, end, duration_us), text))
    segments = document.get("fallbackSegments", [])
    if type(segments) is not list:
        raise _damaged_words(str(document.get("runId", "")))
    for segment in segments:
        words.append(
            AsrSentenceFallback(
                media_id,
                SourceRange(segment["startUs"], segment["endUs"], duration_us),
                segment["text"],
                segment["uncertainty"],
            )
        )
    return tuple(words)


async def _load_verified_asr_words(
    project: Path, run_id: str, result_hash: str
) -> tuple[TimedSpeech, ...] | None:
    """Explicit bindings must verify; only a trusted empty result permits fallback."""
    document = await load_asr_words_projection(project, run_id, result_hash)
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        bundle = await store.load_media_bundle(run_id)
        asset = bundle.asset
        if asset is None:
            raise _missing_words(run_id)
        if (
            bundle.audio is None
            or document["mediaId"] != asset.media_id
            or document["sourceSha256"] != asset.sha256
            or document["audioSha256"] != bundle.audio.sha256
            or document["clockDigest"] != clock_digest(bundle.audio, asset)
        ):
            raise _damaged_words(run_id)
        return _words_from_document(document, asset.media_id, asset.duration_us)
    finally:
        await store.close()


async def load_trusted_asr_words(
    project: Path,
    run_id: str,
    result_hash: str,
    *,
    strict: bool = False,
) -> tuple[TimedSpeech, ...] | None:
    """Preserve optional-reader compatibility; explicit render bindings use strict mode."""
    try:
        return await _load_verified_asr_words(project, run_id, result_hash)
    except AppError:
        if strict:
            raise
        return None


WordBinding = tuple[str, str]


def _word_binding(raw: object) -> WordBinding:
    if not isinstance(raw, dict) or set(raw) != {"runId", "resultHash"}:
        raise ValueError("word highlight binding")
    run_id = raw["runId"]
    result_hash = raw["resultHash"]
    if (
        not isinstance(run_id, str)
        or not run_id.strip()
        or not isinstance(result_hash, str)
        or not result_hash.strip()
    ):
        raise ValueError("word highlight binding")
    return run_id, result_hash


def parse_word_highlight_request(
    request: dict[str, object],
) -> tuple[bool, WordBinding | None]:
    """Keep the single-binding contract for older callers."""
    if "wordHighlights" in request and type(request["wordHighlights"]) is not bool:
        raise ValueError("word highlight flag")
    return request.get("wordHighlights") is True, (
        _word_binding(request["asrWords"]) if "asrWords" in request else None
    )


def parse_word_highlight_bindings(
    request: dict[str, object],
) -> tuple[bool, tuple[WordBinding, ...]]:
    enabled, single = parse_word_highlight_request(request)
    if "asrWordBindings" not in request:
        return enabled, (single,) if single is not None else ()
    raw = request["asrWordBindings"]
    if single is not None or not isinstance(raw, list) or len(raw) < 2:
        raise ValueError("word highlight bindings")
    bindings = tuple(_word_binding(row) for row in raw)
    if len({run_id for run_id, _ in bindings}) != len(bindings):
        raise ValueError("duplicate word highlight run")
    return enabled, bindings


def _clip_speech_by_run(
    plan: RenderPlan,
    speech: dict[str, tuple[TimedSpeech, ...] | None],
    clip_run_ids: Iterable[str],
) -> tuple[tuple[TimedSpeech, ...], ...]:
    runs = tuple(clip_run_ids)
    if len(runs) != len(plan.clips) or not speech.keys() <= set(runs):
        raise AppError("asr.words_identity", "逐词结果不属于成片素材。", ExitCode.INPUT)
    result = tuple(speech.get(run_id) or () for run_id in runs)
    if any(
        any(item.media_id != clip.asset.media_id for item in rows)
        for rows, clip in zip(result, plan.clips, strict=True)
    ):
        raise AppError("asr.words_identity", "逐词结果不属于成片素材。", ExitCode.INPUT)
    return result


def bound_clip_speech(
    plan: RenderPlan,
    speech: tuple[TimedSpeech, ...] | None,
    run_id: str,
    clip_run_ids: Iterable[str],
) -> tuple[tuple[TimedSpeech, ...], ...]:
    """Never project a verified result into a different run of the same media."""
    return _clip_speech_by_run(plan, {run_id: speech}, clip_run_ids)


async def present_bound_word_highlights(
    project: Path,
    plan: RenderPlan,
    segment_cues: Iterable[SubtitleCue],
    bindings: tuple[WordBinding, ...],
    clip_run_ids: Iterable[str],
    reserved_clip_indexes: Iterable[int] | None = None,
    *,
    legacy_preview: bool = False,
) -> SubtitlePresentation:
    if not bindings:
        return present_subtitles(segment_cues)
    runs = tuple(clip_run_ids)
    if not legacy_preview and not {run_id for run_id, _ in bindings} <= set(runs):
        raise AppError("asr.words_identity", "逐词结果不属于成片素材。", ExitCode.INPUT)
    speech = {
        run_id: await load_trusted_asr_words(project, run_id, digest, strict=True)
        for run_id, digest in bindings
    }
    # Old single-binding previews fall back when there is no word result.
    # If words exist, the same run/clip identity check applies as for rendering.
    if legacy_preview and not any(speech.values()):
        return present_subtitles(segment_cues)
    return present_subtitles(
        segment_cues,
        words=tuple(word for rows in speech.values() for word in rows or ()),
        sidecar_available=any(rows is not None for rows in speech.values()),
        plan=plan,
        reserved_clip_indexes=reserved_clip_indexes,
        per_clip=_clip_speech_by_run(plan, speech, runs),
    )


async def resolve_word_burn_cues(
    project: Path,
    plan: RenderPlan,
    segment_cues: Iterable[SubtitleCue],
    request: dict[str, object],
    reserved_clip_indexes: Iterable[int] | None = None,
    *,
    clip_run_ids: Iterable[str],
) -> tuple[SubtitleCue, ...] | None:
    if request.get("subtitleMode") != "burn":
        return None
    enabled, bindings = parse_word_highlight_bindings(request)
    if not enabled or not bindings:
        return None
    burned = await present_bound_word_highlights(
        project, plan, segment_cues, bindings, clip_run_ids, reserved_clip_indexes
    )
    return burned.cues if burned.custom_burn else None
