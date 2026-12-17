"""Selected-shot local narration. Output frame boundaries come from the saved edit."""

import asyncio
import hashlib
import json
import re
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast

from gamingcreator.application.narration import NarrationArtifact, NarrationRequest
from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.cosyvoice_tts import CLOUD_PREFIXES
from gamingcreator.infrastructure.sapi_narration import (
    expected_merged_narration_text,
    splice_local_narration,
    synthesize_local_narration,
)
from gamingcreator.ui.revision_jobs import editable_clips, load_chain

_FIELDS = {"parentJobId", "planId", "clipId", "expectedParentReceiptSha256"}


class SegmentNarrationError(ValueError):
    """A local edit declined without altering the saved narration."""


@dataclass(frozen=True)
class NarrationSegment:
    placement: dict[str, Any]
    frame_count: int
    fps: int
    base: NarrationArtifact | None
    provenance: dict[str, object]

    def check_fit(self, artifact: NarrationArtifact) -> None:
        if artifact.sample_count * self.fps > self.frame_count * artifact.sample_rate:
            raise SegmentNarrationError("新旁白超过选中镜头的时长，请缩短文字后重试。")


def _selected_row(edl: dict[str, Any], root_sha: str, clip_id: str) -> dict[str, Any]:
    rows = editable_clips(edl, root_sha)
    for index, row in enumerate(rows):
        if row["clipId"] != clip_id:
            continue
        if any(
            neighbor.get("transitionIn", {}).get("frames", 0) != 0
            for neighbor in rows[index : index + 2]
        ):
            raise SegmentNarrationError("选中镜头与相邻镜头有叠化，请先保留为直切后再改旁白。")
        return row
    raise SegmentNarrationError("所选镜头不属于当前保存版本。")


def _shot_identity(row: dict[str, Any]) -> str:
    speed = row.get("speed", {"numerator": 1, "denominator": 1})
    ratio = Fraction(speed["numerator"], speed["denominator"])
    identity = {key: row[key] for key in ("runId", "sourceSha256", "startUs", "endUs")}
    identity["speed"] = [ratio.numerator, ratio.denominator]
    return hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def resolve(jobs: Any, request: dict[str, Any]) -> NarrationSegment:
    if request["voiceId"].startswith("piper:"):
        raise SegmentNarrationError("Piper 只支持整篇内部试听，不能单独替换镜头旁白。")
    scope = request.get("segment")
    if (
        not isinstance(scope, dict)
        or set(scope) != _FIELDS
        or any(not isinstance(value, str) or not value for value in scope.values())
        or not re.fullmatch(r"[a-f0-9]{64}", scope["clipId"])
        or not re.fullmatch(r"[a-f0-9]{64}", scope["expectedParentReceiptSha256"])
        or request["voiceId"].startswith(CLOUD_PREFIXES)
        or "costConfirmationYuan" in request
    ):
        raise SegmentNarrationError("分段旁白需要有效的已保存镜头、本机声音和版本身份。")
    chain = load_chain(jobs, scope["parentJobId"], scope["planId"], read_only=True)
    if (
        chain.project_id != request["projectId"]
        or chain.digest != scope["expectedParentReceiptSha256"]
    ):
        raise SegmentNarrationError("剪辑版本或项目已变化，请重新选择镜头。")
    row = _selected_row(chain.edl, chain.root_sha, scope["clipId"])
    start, frames, fps = row["outputStartFrame"], row["outputFrames"], chain.plan.fps
    shot = {
        **scope,
        "shotStartFrame": start,
        "shotFrames": frames,
        "shotIdentitySha256": _shot_identity(row),
        "fps": fps,
        "replacementTextSha256": hashlib.sha256(request["text"].encode()).hexdigest(),
    }
    selection, base = chain.narration, chain.narration_asset
    if selection is None:
        return NarrationSegment(
            {**shot, "startFrame": start, "gainDb": 0, "ducking": "off"}, frames, fps, None, {}
        )
    if (
        base is None
        or base.voice.engine != "windows-sapi"
        or base.voice.voice_id != request["voiceId"]
    ):
        raise SegmentNarrationError("已挂接的旁白须使用同一个本机音色。")
    rate = base.sample_rate
    left = ((start - selection.start_frame) * rate + fps - 1) // fps
    right = (start + frames - selection.start_frame) * rate // fps
    provenance = {
        **scope,
        "baseAssetJobId": selection.asset_job_id,
        "baseReceiptSha256": selection.receipt_sha256,
        "startSample": left,
        "endSample": right,
    }
    result = NarrationSegment(
        {
            **shot,
            "startFrame": min(selection.start_frame, start),
            "gainDb": selection.gain_db,
            "ducking": selection.ducking,
        },
        frames,
        fps,
        base,
        provenance,
    )
    _expected_text(result, request["text"])
    return result


def _expected_text(segment: NarrationSegment, text: str) -> str:
    if segment.base is None:
        return text
    try:
        return expected_merged_narration_text(
            segment.base,
            text,
            cast(int, segment.provenance["startSample"]),
            cast(int, segment.provenance["endSample"]),
        )
    except ValueError as error:
        raise SegmentNarrationError(
            "所选镜头缺少可单独替换的旁白区间，或有原句跨过边界。请先调整镜头或旁白。"
        ) from error


def verify(request: dict[str, Any], artifact: NarrationArtifact) -> dict[str, Any]:
    receipt = json.loads(artifact.receipt_path.read_text(encoding="utf-8"))
    placement = receipt.get("segmentPlacement")
    expected = {
        **request["segment"],
        "replacementTextSha256": hashlib.sha256(request["text"].encode()).hexdigest(),
    }
    if not isinstance(placement, dict) or any(
        placement.get(key) != value for key, value in expected.items()
    ):
        raise ValueError("Narration placement differs from its saved request.")
    if receipt["schemaVersion"] == "creation-narration-receipt-v1":
        if artifact.text_sha256 != expected["replacementTextSha256"]:
            raise ValueError("Narration segment text differs from its saved request.")
    elif any(receipt["splice"].get(key) != value for key, value in request["segment"].items()):
        raise ValueError("Narration segment provenance differs from the saved edit.")
    return placement


def check_attachment(
    receipt: dict[str, Any],
    selection: Any,
    request: dict[str, Any],
    context: tuple[str, str, str, dict[str, Any]] | None,
    fps: int,
) -> None:
    if "segmentPlacement" not in receipt:
        return
    if context is None:
        raise SegmentNarrationError("分段旁白需要从对应的已保存镜头挂接。")
    parent_sha, plan_id, root_sha, revised = context
    placement = receipt["segmentPlacement"]
    row = _selected_row(revised, root_sha, placement["clipId"])
    if any(
        placement.get(key) != value
        for key, value in {
            "parentJobId": request.get("parentJobId"),
            "planId": plan_id,
            "expectedParentReceiptSha256": parent_sha,
            "fps": fps,
            "shotStartFrame": row["outputStartFrame"],
            "shotFrames": row["outputFrames"],
            "shotIdentitySha256": _shot_identity(row),
            "startFrame": selection.start_frame,
            "gainDb": selection.gain_db,
            "ducking": selection.ducking,
        }.items()
    ):
        raise SegmentNarrationError("分段旁白与目标镜头或剪辑版本不一致，请重新合成。")


async def generate(
    jobs: Any,
    directory: Path,
    request: dict[str, Any],
    narration: NarrationRequest,
    context: CancellationContext,
) -> None:
    segment = await asyncio.to_thread(resolve, jobs, request)
    result = jobs.safe(directory / "result")
    with TemporaryDirectory(prefix="local-speech-", dir=directory) as temporary:
        spoken = await synthesize_local_narration(narration, Path(temporary) / "take", context)
        context.check_cancelled()
        if segment.base is None:
            segment.check_fit(spoken)
            spoken.directory.rename(result)
        else:
            try:
                await asyncio.to_thread(
                    splice_local_narration,
                    result,
                    narration,
                    segment.base,
                    spoken,
                    cast(int, segment.provenance["startSample"]),
                    cast(int, segment.provenance["endSample"]),
                    context,
                    segment.provenance,
                )
            except ValueError as error:
                raise SegmentNarrationError(
                    "新旁白无法放入选中镜头。请缩短文字并使用原来的本机音色。"
                ) from error
        context.check_cancelled()
        path = result / "receipt.json"
        jobs.save(path, {**jobs.read(path), "segmentPlacement": segment.placement})
