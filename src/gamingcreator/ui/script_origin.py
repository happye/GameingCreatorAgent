"""Bounded attribution of a Studio rough assembly; never evidence of what a frame shows."""

import re
from typing import Any

from gamingcreator.application.creative_planner import plan_content_signature
from gamingcreator.application.manual_selection import MANUAL_FPS
from gamingcreator.ui import script_text

_METHODS = {"matched", "filename", "inferred", "duration", "screenText"}
_FIELDS = {
    "schemaVersion",
    "selectionClaim",
    "narrationAssetJobId",
    "narrationReceiptSha256",
    "methods",
}
TITLE = "按稿自动粗剪（非语义）"


def _claim(value: object, count: int) -> dict[str, Any]:
    if not isinstance(value, dict) or value.keys() - {"screenText"} != _FIELDS:
        raise ValueError("整片粗剪来源字段无效。")
    methods = value["methods"]
    if (
        value["schemaVersion"] != "script-first-origin-v1"
        or value["selectionClaim"] != "whole-recording-v1"
        or not isinstance(value["narrationAssetJobId"], str)
        or not re.fullmatch(r"[0-9a-f]{32}", value["narrationAssetJobId"])
        or not isinstance(value["narrationReceiptSha256"], str)
        or not re.fullmatch(r"[0-9a-f]{64}", value["narrationReceiptSha256"])
        or not isinstance(methods, list)
        or len(methods) != count
        or not all(isinstance(m, str) and m in _METHODS for m in methods)
    ):
        raise ValueError("整片粗剪方式、录音或镜数无效。")
    return value


def _speech_frames(timing: dict[str, Any]) -> list[int]:
    # Mirror measuredRows: contiguous PCM intervals, skipped whitespace extends
    # the next cue, trailing whitespace belongs to the final spoken shot.
    rate, end = timing["sampleRate"], timing["sampleCount"]
    sample = previous = 0
    frames = []
    for span in timing["spans"]:
        if span["startSample"] != sample or not sample <= span["endSample"] <= end:
            raise ValueError("旁白采样时钟不连续。")
        sample = span["endSample"]
        if not span["text"].strip():
            continue
        boundary = (sample * MANUAL_FPS + rate - 1) // rate
        if boundary <= previous:
            raise ValueError("旁白单句不足一帧。")
        frames.append(boundary - previous)
        previous = boundary
    if not frames or sample != end:
        raise ValueError("整片粗剪需要完整的本机旁白计时。")
    frames[-1] += (end * MANUAL_FPS + rate - 1) // rate - previous
    return frames


def _shot_frames(clips: list[dict[str, Any]]) -> list[int]:
    occupied: dict[str, list[tuple[int, int]]] = {}
    frames = []
    for clip in clips:
        start, end = clip["startUs"], clip["endUs"]
        intervals = occupied.setdefault(clip["sourceSha256"], [])
        if any(start < after and before < end for before, after in intervals):
            raise ValueError("整片粗剪不能重复使用同一原片区间。")
        intervals.append((start, end))
        length = (end - start) * MANUAL_FPS // 1_000_000
        if length < 1 or (length * 1_000_000 + MANUAL_FPS - 1) // MANUAL_FPS != end - start:
            raise ValueError("粗剪选段与整帧区间不符。")
        frames.append(length)
    return frames


def describe(jobs: Any, project: str, clips: list[dict[str, Any]], value: object) -> dict[str, Any]:
    """Only the user interface runs the selection algorithm. Verify clocks, not authorship."""
    claim = _claim(value, len(clips))
    narration = jobs.narration_timing(
        claim["narrationAssetJobId"], project, claim["narrationReceiptSha256"]
    )
    spoken = _speech_frames(narration)
    lengths = _shot_frames(clips)
    tail = len(lengths) - len(spoken)
    total = sum(lengths)
    if (
        tail not in (0, 1)
        or spoken != lengths[: len(spoken)]
        or (tail and claim["methods"][-1] in ("matched", "screenText"))
        or total % MANUAL_FPS
    ):
        raise ValueError("整片粗剪镜头与旁白逐句计时或定长收尾不一致。")
    script_text.validate_history(claim, clips, narration)
    return {
        **claim,
        "verification": "registered-intervals-and-narration-clock-v1",
        "outputFrames": total,
        "tailFrames": lengths[-1] if tail else 0,
    }


def bind(
    jobs: Any, request: dict[str, Any], report: dict[str, Any], *, creating: bool = False
) -> None:
    """Revalidate at creation and when opening the original plan, not on later edits."""
    plan = report["plans"][0]
    if "scriptOrigin" not in request:
        if "scriptOrigin" in plan or plan["structure"] == TITLE:
            raise ValueError("原片方案没有对应的整片粗剪声明。")
        return
    clips, segments = request["manualClips"], plan["segments"]
    origin = describe(jobs, request["projectId"], clips, request["scriptOrigin"])
    position = 0
    for clip, row in zip(clips, segments, strict=True):
        frames = (clip["endUs"] - clip["startUs"]) * MANUAL_FPS // 1_000_000
        if (
            any(row[key] != value for key, value in clip.items())
            or row["outputFrames"] != frames
            or row["outputStartFrame"] != position
        ):
            raise ValueError("原片区间或输出时钟与粗剪记录不符。")
        position += frames
    if (
        origin["outputFrames"] != position
        or request["brief"]["targetDuration"] * MANUAL_FPS != position
        or plan_content_signature(segments) != plan["contentSignature"]
        or report["understandingVerified"] is not False
    ):
        raise ValueError("整片粗剪记录与方案不一致。")
    if creating:
        plan.update(structure=TITLE, scriptOrigin=origin)
    elif plan.get("scriptOrigin") != origin or plan.get("structure") != TITLE:
        raise ValueError("整片粗剪来源已变化。")
