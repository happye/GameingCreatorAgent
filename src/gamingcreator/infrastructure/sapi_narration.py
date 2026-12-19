"""Offline Windows SAPI synthesis in a cancellable, job-isolated subprocess."""

import asyncio
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import wave
from array import array
from contextlib import suppress
from dataclasses import replace
from pathlib import Path

from gamingcreator.application.narration import (
    LocalVoice,
    NarrationArtifact,
    NarrationCaptionSpan,
    NarrationRequest,
)
from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure import cosyvoice_tts, piper_local
from gamingcreator.infrastructure.app_paths import scripts_directory
from gamingcreator.infrastructure.local_paths import is_link
from gamingcreator.infrastructure.media_process import run_media_process

_HELPER = scripts_directory() / "sapi-narration.ps1"
ENGINES = ("windows-sapi", *cosyvoice_tts.LEGACY_MODELS.values(), piper_local.ENGINE)
_CAPTION_BREAK = re.compile(r"(?:[。！？!?；;\n]+|\.(?=[\s”’」』）)】]|$))[”’」』）)】]*")
_RECEIPT_V1 = "creation-narration-receipt-v1"
_RECEIPT_V2 = "creation-narration-receipt-v2"
_SPLICE_IDS = {"parentJobId", "planId", "clipId", "baseAssetJobId"}
_SPLICE_HASHES = {"expectedParentReceiptSha256", "baseReceiptSha256", "replacementReceiptSha256"}
_V2_FIELDS = {
    "schemaVersion",
    "jobId",
    "requestId",
    "projectId",
    "engine",
    "licenseStatus",
    "voice",
    "audio",
    "wavSha256",
    "textSha256",
    "captionSpans",
    "splice",
}


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


async def _invoke(mode: str, request_path: Path, context: CancellationContext) -> bytes:
    if sys.platform != "win32":
        raise AppError(
            "narration.windows_required",
            "工作台服务未运行在 Windows 上。本机旁白需 Windows SAPI，或已预置的 Linux 内部 Piper 试听环境。"
            "请检查工作台所在电脑，仅更换浏览器无效。",
            ExitCode.ENVIRONMENT,
        )
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = await run_media_process(
        [
            str(powershell),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(_HELPER),
            "-Mode",
            mode,
            "-RequestPath",
            str(request_path),
        ],
        context,
        max_stdout_bytes=1024 * 1024,
        max_stderr_bytes=65536,
    )
    return result.stdout


async def list_local_voices(context: CancellationContext | None = None) -> tuple[LocalVoice, ...]:
    context = context or CancellationContext("local-voices", 30)
    cache = _HELPER.parent.parent / ".cache" / "narration"
    cache.mkdir(parents=True, exist_ok=True)
    if any(is_link(p) for p in (cache, *cache.parents)):
        raise ValueError("Narration scratch directory cannot use links.")
    with tempfile.TemporaryDirectory(prefix="voices-", dir=cache) as temporary:
        request_path = Path(temporary) / "request.json"
        request_path.write_text("{}", encoding="utf-8")
        records = json.loads((await _invoke("list", request_path, context)).decode("utf-8-sig"))
    voices = tuple(
        LocalVoice(item["voiceId"], item["description"], item["language"]) for item in records
    )
    if len({voice.voice_id for voice in voices}) != len(voices):
        raise ValueError("Duplicate installed voice identities.")
    return tuple(sorted(voices, key=lambda voice: voice.voice_id))


def _pcm(path: Path) -> tuple[int, int, int, int]:
    with wave.open(str(path), "rb") as audio:
        rate, channels, width, count = (
            audio.getframerate(),
            audio.getnchannels(),
            audio.getsampwidth(),
            audio.getnframes(),
        )
        if audio.getcomptype() != "NONE" or count <= 0 or rate <= 0 or channels <= 0:
            raise ValueError("Narration must be nonempty PCM WAV.")
        # Chunked: long narrations are checked without loading the whole file.
        read, audible = 0, False
        while read < count:
            data = audio.readframes(min(65536, count - read))
            if not data:
                break
            read += len(data) // (channels * width)
            audible = audible or any(data)
        if read != count or not audible:
            raise ValueError("Narration PCM is truncated or silent.")
    return rate, channels, width, count


def _caption_parts(text: str) -> list[str]:
    edges = [0, *(match.end() for match in _CAPTION_BREAK.finditer(text)), len(text)]
    return [text[start:end] for start, end in zip(edges, edges[1:], strict=False) if end > start]


def _caption_spans(
    rows: object, text: str, sample_count: int, *, sparse: bool = False
) -> tuple[NarrationCaptionSpan, ...]:
    if not isinstance(rows, list) or not rows or len(rows) > len(text):
        raise ValueError("Invalid narration caption records.")
    spans = []
    previous_end = 0
    fields = {"startSample", "endSample", "text"} if sparse else {"endSample", "text"}
    for row in rows:
        if not isinstance(row, dict) or row.keys() != fields:
            raise ValueError("Invalid narration caption record.")
        start = row["startSample"] if sparse else previous_end
        end, part = row["endSample"], row["text"]
        if (
            type(start) is not int
            or type(end) is not int
            or not previous_end <= start <= end <= sample_count
            or not isinstance(part, str)
            or (sparse and not part)
        ):
            raise ValueError("Narration caption extent differs from WAV.")
        spans.append(NarrationCaptionSpan(start, end, part))
        previous_end = end
    if (not sparse and previous_end != sample_count) or "".join(
        span.text for span in spans
    ) != text:
        raise ValueError("Narration captions differ from WAV or saved text.")
    return tuple(spans)


def _check_splice(provenance: object, sample_count: int) -> None:
    if not isinstance(provenance, dict) or provenance.keys() != (
        _SPLICE_IDS | _SPLICE_HASHES | {"startSample", "endSample"}
    ):
        raise ValueError("Invalid narration splice provenance.")
    start, end = provenance["startSample"], provenance["endSample"]
    if (
        type(start) is not int
        or type(end) is not int
        or not -sample_count <= start < end <= sample_count
        or end - start > sample_count
        or any(not isinstance(provenance[key], str) or not provenance[key] for key in _SPLICE_IDS)
        or any(
            not isinstance(provenance[key], str)
            or not re.fullmatch(r"[0-9a-f]{64}", provenance[key])
            for key in _SPLICE_HASHES
        )
    ):
        raise ValueError("Invalid narration splice provenance.")


def read_narration_artifact(
    directory: Path, expected_receipt_sha256: str | None = None
) -> NarrationArtifact:
    directory = Path(directory)
    wav_path, text_path, receipt_path = (
        directory / "narration.wav",
        directory / "narration.txt",
        directory / "receipt.json",
    )
    for path in (wav_path, text_path, receipt_path, directory, *directory.parents):
        if is_link(path):
            raise ValueError("Narration assets cannot be symbolic links.")
    receipt_bytes = receipt_path.read_bytes()
    receipt_sha = hashlib.sha256(receipt_bytes).hexdigest()
    if expected_receipt_sha256 is not None and receipt_sha != expected_receipt_sha256:
        raise ValueError("Narration receipt content differs from expected SHA256.")
    receipt = json.loads(receipt_bytes.decode("utf-8"))
    if not isinstance(receipt, dict) or receipt.get("schemaVersion") not in (
        _RECEIPT_V1,
        _RECEIPT_V2,
    ):
        raise ValueError("Unsupported narration receipt.")
    sparse = receipt["schemaVersion"] == _RECEIPT_V2
    if sparse and (
        receipt.keys() - {"requestDigest", "segmentPlacement"} != _V2_FIELDS
        or (
            "requestDigest" in receipt
            and not re.fullmatch(r"[a-f0-9]{64}", str(receipt["requestDigest"]))
        )
        or ("segmentPlacement" in receipt and not isinstance(receipt["segmentPlacement"], dict))
        or receipt["engine"] != "windows-sapi"
        or not isinstance(receipt["voice"], dict)
        or receipt["voice"].keys() != {"voiceId", "description", "language"}
        or not all(isinstance(value, str) for value in receipt["voice"].values())
        or not isinstance(receipt["jobId"], str)
    ):
        raise ValueError("Invalid narration splice receipt.")
    if receipt["engine"] not in ENGINES and not any(
        receipt["voice"]["voiceId"].startswith(f"{prefix}{receipt['engine']}:")
        for prefix in cosyvoice_tts.CLOUD_PREFIXES
    ):
        raise ValueError("Invalid narration engine.")
    if receipt["licenseStatus"] != "unknown":
        raise ValueError("Invalid narration engine or license declaration.")
    voice_record = receipt["voice"]
    voice = LocalVoice(
        voice_record["voiceId"],
        voice_record["description"],
        voice_record["language"],
        receipt["engine"],
    )
    request = NarrationRequest(
        receipt["requestId"],
        receipt["projectId"],
        text_path.read_bytes().decode("utf-8"),
        voice.voice_id,
    )
    if not receipt["jobId"] or request.voice_id != voice.voice_id:
        raise ValueError("Invalid narration identity.")
    rate, channels, width, count = _pcm(wav_path)
    actual = {
        "sampleRate": rate,
        "channels": channels,
        "sampleWidth": width,
        "sampleCount": count,
        "durationSeconds": count / rate,
    }
    if (
        voice.engine == piper_local.ENGINE
        or voice.voice_id.startswith("piper:")
        or "piper" in receipt
    ):
        if (
            voice != piper_local.VOICE
            or receipt.get("piper") != piper_local.PIN
            or (rate, channels, width) != (22050, 1, 2)
            or "captionSpans" not in receipt
        ):
            raise ValueError("Invalid Piper narration identity, sample clock or model pin.")
    if receipt["audio"] != actual:
        raise ValueError("Narration WAV format differs from receipt.")
    if sparse:
        _check_splice(receipt["splice"], count)
    wav_sha, text_sha = _sha(wav_path), _sha(text_path)
    if receipt["wavSha256"] != wav_sha or receipt["textSha256"] != text_sha:
        raise ValueError("Narration asset content differs from receipt.")
    spans = (
        _caption_spans(receipt["captionSpans"], request.text, count, sparse=sparse)
        if "captionSpans" in receipt
        else ()
    )
    if voice.engine == piper_local.ENGINE and any(
        span.text.strip() and span.end_sample == span.start_sample for span in spans
    ):
        raise ValueError("Piper produced an empty caption.")
    return NarrationArtifact(
        directory,
        wav_path,
        text_path,
        receipt_path,
        receipt_sha,
        voice,
        rate,
        channels,
        width,
        count,
        wav_sha,
        text_sha,
        spans,
    )


def _trim_pauses(path: Path, offsets: list[int]) -> tuple[list[int], float]:
    """Shorten only the silent tail of each SAPI call; retain the measured speech."""
    with wave.open(str(path), "rb") as audio:
        params = audio.getparams()
        if params.nchannels != 1 or params.sampwidth != 2 or offsets[-1] != params.nframes * 2:
            raise ValueError("无法核对本机语音的采样边界。")
        samples = array("h", audio.readframes(params.nframes))
    result = array("h")
    boundaries = []
    start = 0
    for offset in offsets:
        end = offset // 2
        last = end
        while last > start and abs(samples[last - 1]) <= 16:
            last -= 1
        result.extend(samples[start : min(end, last + params.framerate // 6)])
        boundaries.append(len(result) * 2)
        start = end
    with wave.open(str(path), "wb") as output:
        output.setparams(params)
        output.writeframes(result.tobytes())
    return boundaries, len(result) / params.framerate


async def synthesize_local_narration(
    request: NarrationRequest,
    output_directory: Path,
    context: CancellationContext,
    *,
    max_seconds: int | None = None,
) -> NarrationArtifact:
    context.check_cancelled()
    voices = await list_local_voices(context)
    voice = next((item for item in voices if item.voice_id == request.voice_id), None)
    if voice is None:
        raise ValueError("Requested local voice is not installed.")
    directory = Path(output_directory).absolute()
    if any(is_link(p) for p in (directory, *directory.parents)):
        raise ValueError("Narration output cannot use links.")
    # Exclusive directory ownership: never merge into or erase another job's assets.
    directory.mkdir(parents=False, exist_ok=False)
    request_path = directory / "request.json"
    wav_path = directory / "narration.wav"
    parts = _caption_parts(request.text)
    try:
        payload = {
            "text": request.text,
            "voiceId": voice.voice_id,
            "wavPath": str(wav_path),
            "captionParts": parts,
        }
        # Pick the slowest SAPI rate that fits, measuring real output at every step.
        for rate in range(11):
            context.check_cancelled()
            request_path.write_text(
                json.dumps(dict(payload, rate=rate), ensure_ascii=False), encoding="utf-8"
            )
            response = await _invoke("synthesize", request_path, context)
            offsets = json.loads(response.decode("utf-8-sig")).get("chunkEndBytes")
            if max_seconds is None:
                break
            offsets, seconds = _trim_pauses(wav_path, offsets)
            if seconds <= max_seconds:
                break
            if rate == 10:
                raise AppError(
                    "narration.over_limit",
                    f"保留全文，最高语速仍需 {seconds:.1f} 秒，超过 {max_seconds} 秒。",
                    ExitCode.INPUT,
                )
        request_path.unlink()
        return _seal(directory, request, voice, "windows-sapi", context, parts, offsets)
    except BaseException:
        _discard(directory)
        raise


async def synthesize_piper_narration(
    repository: Path,
    request: NarrationRequest,
    output_directory: Path,
    context: CancellationContext,
) -> NarrationArtifact:
    """Use the same exclusively owned result, measured PCM captions and cleanup as SAPI."""
    context.check_cancelled()
    directory = output_directory.absolute()
    if request.voice_id != piper_local.VOICE.voice_id or any(
        is_link(p) for p in (directory, *directory.parents)
    ):
        raise ValueError("Invalid local voice or output directory.")
    directory.mkdir(parents=False, exist_ok=False)
    parts = _caption_parts(request.text)
    try:
        offsets = await piper_local.synthesize(
            repository, parts, directory / "narration.wav", context
        )
        return _seal(
            directory, request, piper_local.VOICE, piper_local.ENGINE, context, parts, offsets
        )
    except BaseException:
        _discard(directory)
        raise


async def synthesize_cloud_narration(
    request: NarrationRequest, output_directory: Path, context: CancellationContext
) -> tuple[NarrationArtifact, int | None, str]:
    """One paid call; returns the asset, billed characters and provider request id."""
    name = cosyvoice_tts.voice_name(request.voice_id)
    selected = cosyvoice_tts.catalog()[name]
    voice = LocalVoice(request.voice_id, selected.label, "zh-CN", selected.model)
    directory = Path(output_directory).absolute()
    if any(is_link(p) for p in (directory, *directory.parents)):
        raise ValueError("Narration output cannot use links.")
    context.check_cancelled()
    directory.mkdir(parents=False, exist_ok=False)
    try:
        speech = await asyncio.to_thread(cosyvoice_tts.synthesize, request.text, name)
        with (directory / "narration.wav").open("xb") as stream:
            stream.write(speech.audio)
        artifact = _seal(directory, request, voice, voice.engine, context)
        return artifact, speech.billed_characters, speech.request_id
    except BaseException:
        _discard(directory)
        raise


def _discard(directory: Path) -> None:
    for name in ("receipt.json", "narration.txt", "narration.wav", "request.json"):
        with suppress(OSError):
            (directory / name).unlink(missing_ok=True)
    with suppress(OSError):
        directory.rmdir()


def _outside_splice(
    base: NarrationArtifact, start_sample: int, end_sample: int
) -> tuple[list[NarrationCaptionSpan], list[NarrationCaptionSpan]]:
    if (
        not base.caption_spans
        or type(start_sample) is not int
        or type(end_sample) is not int
        or start_sample >= end_sample
    ):
        raise ValueError("Narration splice requires a valid sample interval and saved captions.")
    before, after = [], []
    for span in base.caption_spans:
        start, end = span.start_sample, span.end_sample
        if start < start_sample < end or start < end_sample < end:
            raise ValueError("Narration splice crosses an existing caption.")
        if end <= start_sample:
            before.append(span)
        elif start >= end_sample:
            after.append(span)
    return before, after


def expected_merged_narration_text(
    base: NarrationArtifact, replacement_text: str, start_sample: int, end_sample: int
) -> str:
    before, after = _outside_splice(base, start_sample, end_sample)
    return (
        "".join(span.text for span in before)
        + replacement_text
        + "".join(span.text for span in after)
    )


def _copy_frames(
    source: wave.Wave_read,
    output: wave.Wave_write,
    count: int,
    context: CancellationContext,
) -> None:
    frame_bytes = source.getnchannels() * source.getsampwidth()
    while count:
        context.check_cancelled()
        chunk = min(count, 65536)
        data = source.readframes(chunk)
        if len(data) != chunk * frame_bytes:
            raise ValueError("Narration PCM is truncated.")
        output.writeframesraw(data)
        count -= chunk


def _write_spliced_pcm(
    output_path: Path,
    base: NarrationArtifact,
    replacement: NarrationArtifact,
    start_sample: int,
    end_sample: int,
    context: CancellationContext,
) -> None:
    with (
        wave.open(str(base.wav_path), "rb") as original,
        wave.open(str(replacement.wav_path), "rb") as speech,
        wave.open(str(output_path), "wb") as output,
    ):
        output.setparams(original.getparams())
        silence = (b"\x80" if base.sample_width == 1 else b"\x00") * (
            base.channels * base.sample_width
        )

        def fill_silence(remaining: int) -> None:
            while remaining > 0:
                context.check_cancelled()
                chunk = min(remaining, 65536)
                output.writeframesraw(silence * chunk)
                remaining -= chunk

        _copy_frames(original, output, min(base.sample_count, max(0, start_sample)), context)
        fill_silence(start_sample - base.sample_count)
        _copy_frames(speech, output, replacement.sample_count, context)
        fill_silence(end_sample - start_sample - replacement.sample_count)
        fill_silence(-end_sample)
        suffix_start = min(base.sample_count, max(0, end_sample))
        original.setpos(suffix_start)
        _copy_frames(original, output, base.sample_count - suffix_start, context)


def splice_local_narration(
    directory: Path,
    request: NarrationRequest,
    base: NarrationArtifact,
    replacement: NarrationArtifact,
    start_sample: int,
    end_sample: int,
    context: CancellationContext,
    provenance: dict[str, object],
) -> NarrationArtifact:
    """Replace a full-caption interval in verified offline assets on their PCM clock."""
    context.check_cancelled()
    before, after = _outside_splice(base, start_sample, end_sample)
    if (
        base.voice.engine != "windows-sapi"
        or replacement.voice.engine != "windows-sapi"
        or base.voice.voice_id != replacement.voice.voice_id
        or request.voice_id != base.voice.voice_id
        or (base.sample_rate, base.channels, base.sample_width)
        != (replacement.sample_rate, replacement.channels, replacement.sample_width)
    ):
        raise ValueError("Narration splice requires matching local voices and PCM formats.")
    if replacement.sample_count > end_sample - start_sample:
        raise ValueError("Replacement narration does not fit the selected interval.")
    if "".join(span.text for span in replacement.caption_spans) != request.text:
        raise ValueError("Replacement narration captions do not match the requested text.")
    placed = [
        NarrationCaptionSpan(
            start_sample + span.start_sample, start_sample + span.end_sample, span.text
        )
        for span in replacement.caption_spans
    ]
    origin_sample = min(0, start_sample)
    spans = [
        NarrationCaptionSpan(
            span.start_sample - origin_sample, span.end_sample - origin_sample, span.text
        )
        for span in (*before, *placed, *after)
    ]
    merged = replace(request, text="".join(span.text for span in spans))
    if (
        provenance.get("baseReceiptSha256") != base.receipt_sha256
        or provenance.get("startSample") != start_sample
        or provenance.get("endSample") != end_sample
    ):
        raise ValueError(
            "Narration splice provenance differs from the base asset or sample interval."
        )
    provenance = {**provenance, "replacementReceiptSha256": replacement.receipt_sha256}
    total_samples = max(base.sample_count, end_sample) - origin_sample
    _check_splice(provenance, total_samples)
    directory = Path(directory).absolute()
    if any(is_link(path) for path in (directory, *directory.parents)):
        raise ValueError("Narration output cannot use links.")
    from gamingcreator.infrastructure.media_process import MediaOutputLimit, _output_error

    budget = MediaOutputLimit(directory / "narration.wav", (1 << 32) - 1)
    output_bytes = total_samples * base.channels * base.sample_width + 44
    if output_bytes >= min(budget.max_bytes, budget.directory_max_bytes):
        raise _output_error("media.file_limit")
    if shutil.disk_usage(directory.parent).free < output_bytes + budget.minimum_free_bytes:
        raise _output_error("media.disk_space")
    directory.mkdir(parents=False, exist_ok=False)
    try:
        _write_spliced_pcm(
            directory / "narration.wav", base, replacement, start_sample, end_sample, context
        )
        artifact = _seal(
            directory, merged, base.voice, "windows-sapi", context, splice=(spans, provenance)
        )
        context.check_cancelled()
        return artifact
    except BaseException:
        _discard(directory)
        raise


def _seal(
    directory: Path,
    request: NarrationRequest,
    voice: LocalVoice,
    engine: str,
    context: CancellationContext,
    caption_parts: list[str] | None = None,
    byte_offsets: list[int] | None = None,
    *,
    splice: tuple[list[NarrationCaptionSpan], dict[str, object]] | None = None,
) -> NarrationArtifact:
    """Write the text and receipt next to a finished WAV, then read the asset back strictly."""
    wav_path, text_path, receipt_path = (
        directory / "narration.wav",
        directory / "narration.txt",
        directory / "receipt.json",
    )
    context.check_cancelled()
    rate, channels, width, count = _pcm(wav_path)
    with text_path.open("xb") as stream:
        stream.write(request.text.encode("utf-8"))
    receipt: dict[str, object] = {
        "schemaVersion": _RECEIPT_V1,
        "jobId": context.run_id,
        "requestId": request.request_id,
        "projectId": request.project_id,
        "engine": engine,
        "licenseStatus": "unknown",
        "voice": {
            "voiceId": voice.voice_id,
            "description": voice.description,
            "language": voice.language,
        },
        "audio": {
            "sampleRate": rate,
            "channels": channels,
            "sampleWidth": width,
            "sampleCount": count,
            "durationSeconds": count / rate,
        },
        "wavSha256": _sha(wav_path),
        "textSha256": _sha(text_path),
    }
    if engine == piper_local.ENGINE:
        receipt["piper"] = piper_local.PIN
    if byte_offsets is not None and caption_parts is not None:
        block_align = channels * width
        if len(byte_offsets) != len(caption_parts) or any(
            type(offset) is not int or offset % block_align for offset in byte_offsets
        ):
            raise ValueError("Narration caption boundaries must follow the PCM sample clock.")
        spans = [
            {"endSample": offset // block_align, "text": part}
            for offset, part in zip(byte_offsets, caption_parts, strict=True)
        ]
        _caption_spans(spans, request.text, count)
        receipt["captionSpans"] = spans
    if splice is not None:
        splice_spans, provenance = splice
        receipt.update(
            schemaVersion=_RECEIPT_V2,
            captionSpans=[
                {"startSample": span.start_sample, "endSample": span.end_sample, "text": span.text}
                for span in splice_spans
            ],
            splice=provenance,
        )
    context.check_cancelled()
    with receipt_path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    return read_narration_artifact(directory)
