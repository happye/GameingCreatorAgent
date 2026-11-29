"""Build a source-bound edit from the creator's own ordered footage intervals."""

import re
from typing import Any

from gamingcreator.application.browser_source_clock import build_source_clock
from gamingcreator.application.creative_planner import plan_content_signature
from gamingcreator.application.storage import RunStatus, StageStatus, StoredTimeline

MANUAL_SOURCE = "manual"
MANUAL_FPS = 30
_MICROSECONDS = 1_000_000
_MAX_DURATION_US = 86_400 * _MICROSECONDS
_CLIP_KEYS = {"runId", "sourceSha256", "startUs", "endUs"}


def normalize_manual_clips(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not 1 <= len(value) <= 100:
        raise ValueError("请保留 1 到 100 个素材片段。")
    total = 0
    normalized = []
    for row in value:
        if not isinstance(row, dict) or set(row) != _CLIP_KEYS:
            raise ValueError("选段必须包含录像、原片校对码、入点和出点。")
        run_id, sha256, start, end = (
            row["runId"],
            row["sourceSha256"],
            row["startUs"],
            row["endUs"],
        )
        if (
            not isinstance(run_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", run_id)
            or not isinstance(sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", sha256)
        ):
            raise ValueError("选段的录像或原片校对码无效，请重新选择。")
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= _MAX_DURATION_US
        ):
            raise ValueError("选段出点必须晚于入点，且在 24 小时内。")
        normalized.append(dict(row))
        total += end - start
    if total > _MAX_DURATION_US:
        raise ValueError("选段总时长不能超过 24 小时。")
    return normalized


def manual_segments(
    clips: object, timelines: tuple[StoredTimeline, ...], *, require_prepared: bool = False
) -> list[dict[str, object]]:
    sources = {timeline.run.run_id: timeline for timeline in timelines}
    rows: list[dict[str, object]] = []
    position = 0
    seen: set[tuple[str, int, int]] = set()
    for clip in normalize_manual_clips(clips):
        timeline = sources.get(clip["runId"])
        if timeline is None or timeline.run.asset.sha256 != clip["sourceSha256"]:
            raise ValueError("选段的原片与当前项目不匹配，请重新选择。")
        if (
            require_prepared
            and timeline.run.status != RunStatus.COMPLETED
            and not any(
                stage.stage_id == "media" and stage.status == StageStatus.COMPLETED
                for stage in timeline.checkpoints
            )
        ):
            raise ValueError("这段录像仍在准备，完成后再选段。")
        asset = timeline.run.asset
        start, end = clip["startUs"], clip["endUs"]
        clock = build_source_clock(asset)
        if clock is None or not clock.video_start_us <= start < end <= clock.video_end_us:
            raise ValueError("入点或出点超出原片画面范围，请重新选择。")
        frames = (end - start) * MANUAL_FPS // _MICROSECONDS
        if not frames:
            raise ValueError("选段太短，至少要有一帧。")
        end = start + (frames * _MICROSECONDS + MANUAL_FPS - 1) // MANUAL_FPS
        interval = (asset.sha256, start, end)
        if interval in seen:
            raise ValueError("同一个原片区间只能添加一次。")
        seen.add(interval)
        rows.append(
            {
                **clip,
                "endUs": end,
                "sourceMode": MANUAL_SOURCE,
                "mediaId": asset.media_id,
                "sourcePath": str(asset.source_path),
                "sourceDurationUs": asset.duration_us,
                "outputStartFrame": position,
                "outputFrames": frames,
                "evidenceIds": [],
                "scriptDraft": "",
            }
        )
        position += frames
    return rows


def build_manual_report(
    clips: object, timelines: tuple[StoredTimeline, ...], brief: dict[str, Any]
) -> dict[str, Any]:
    rows = manual_segments(clips, timelines, require_prepared=True)
    return {
        "schemaVersion": "creation-plan-v1",
        "planner": "manual-selection-v1",
        "sourceMode": MANUAL_SOURCE,
        "understandingVerified": False,
        "fps": MANUAL_FPS,
        "brief": brief,
        "plans": [
            {
                "id": MANUAL_SOURCE,
                "structure": "手动选段",
                "segments": rows,
                "contentSignature": plan_content_signature(rows),
                "gaps": [],
                "ready": True,
                "advisories": [],
                "scriptStatus": "manual-selection",
            }
        ],
    }
