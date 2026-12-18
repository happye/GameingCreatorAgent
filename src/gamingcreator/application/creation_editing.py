"""Pure, source-bound snapshots for trimming, ordering and deleting saved clips."""

from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from typing import Any

from gamingcreator.application.creative_planner import overlaps_observation
from gamingcreator.application.rendering import (
    TRANSITIONS,
    RenderClip,
    RenderPlan,
    output_start_frames,
    validate_render_plan,
)
from gamingcreator.application.storage import StoredTimeline
from gamingcreator.domain.camera import Camera
from gamingcreator.domain.time import SourceRange

REVISION_SCHEMA = "edit-decision-revision-v1"
REVISION_SCHEMA_V2 = "edit-decision-revision-v2"
REVISION_SCHEMA_V3 = "edit-decision-revision-v3"
_EDIT_KEYS_V2 = {"clipId", "startUs", "endUs", "speed"}
_EDIT_KEYS_V3 = _EDIT_KEYS_V2 | {"transitionIn"}
_EDIT_KEYS = {"clipId", "startUs", "outputFrames"}
_ROW_VARIABLES = _EDIT_KEYS | {"endUs", "outputStartFrame", "speed", "transitionIn", "camera"}


def editable_clips(edl: dict[str, Any], root_receipt_sha: str) -> list[dict[str, Any]]:
    """Return detached rows with stable root identities (never trust root clip IDs)."""
    if (
        not isinstance(root_receipt_sha, str)
        or len(root_receipt_sha) != 64
        or any(c not in "0123456789abcdef" for c in root_receipt_sha)
    ):
        raise ValueError("Invalid root receipt SHA256.")
    schema = edl.get("schemaVersion")
    if schema not in ("edit-decision-v1", REVISION_SCHEMA, REVISION_SCHEMA_V2, REVISION_SCHEMA_V3):
        raise ValueError("Unsupported editing schema.")
    if (
        schema in (REVISION_SCHEMA, REVISION_SCHEMA_V2, REVISION_SCHEMA_V3)
        and edl.get("rootReceiptSha256") != root_receipt_sha
    ):
        raise ValueError("Revision belongs to another root receipt.")
    rows = edl.get("segments")
    if not isinstance(rows, list) or not rows or any(not isinstance(r, dict) for r in rows):
        raise ValueError("Editing requires nonempty segment rows.")
    result: list[dict[str, Any]] = deepcopy(rows)
    for index, row in enumerate(result):
        if schema == "edit-decision-v1":
            expected = sha256(f"{root_receipt_sha}:{index}".encode()).hexdigest()
            if "clipId" in row and row["clipId"] != expected:
                raise ValueError("Root clip identity was changed.")
            row["clipId"] = expected
        elif not isinstance(row.get("clipId"), str) or not row["clipId"]:
            raise ValueError("Missing revision clip identity.")
    if len({row["clipId"] for row in result}) != len(result):
        raise ValueError("Duplicate clip identity.")
    return result


def _apply_visuals(row: dict[str, Any], edit: dict[str, Any], frames: int) -> None:
    if "camera" in edit:
        if edit["camera"] is None:
            row.pop("camera", None)
        else:
            row["camera"] = deepcopy(edit["camera"])
    Camera.read(row.get("camera"), frames)
    _transition(edit["transitionIn"])
    row["transitionIn"] = deepcopy(edit["transitionIn"])


def build_revision(
    parent_edl: dict[str, Any], root_receipt_sha: str, edits: list[dict[str, Any]]
) -> dict[str, Any]:
    """Build a full snapshot containing an ordered subset, trimmed inside its parent."""
    rows = editable_clips(parent_edl, root_receipt_sha)
    fps = parent_edl.get("fpsNumerator")
    if type(fps) is not int or not 1 <= fps <= 120 or parent_edl.get("fpsDenominator") != 1:
        raise ValueError("Invalid output clock.")
    if not isinstance(edits, list) or not edits:
        raise ValueError("An edit must retain at least one clip.")
    v3 = all(isinstance(edit, dict) and set(edit) - {"camera"} == _EDIT_KEYS_V3 for edit in edits)
    v2 = v3 or all(isinstance(edit, dict) and set(edit) == _EDIT_KEYS_V2 for edit in edits)
    keys = _EDIT_KEYS_V3 if v3 else _EDIT_KEYS_V2 if v2 else _EDIT_KEYS
    if not v3 and parent_edl.get("schemaVersion") == REVISION_SCHEMA_V3:
        raise ValueError("Editing a v3 parent requires explicit v3 transitions.")
    if not v2 and parent_edl.get("schemaVersion") == REVISION_SCHEMA_V2:
        raise ValueError("Editing a v2 parent requires v2 clips with endUs and speed.")
    available = {row["clipId"]: row for row in rows}
    seen: set[str] = set()
    output: list[dict[str, Any]] = []
    offset = 0
    for edit in edits:
        if not isinstance(edit, dict) or (set(edit) - ({"camera"} if v3 else set())) != keys:
            raise ValueError("Clips must uniformly use exact v1, v2 or v3 editing fields.")
        clip_id = edit["clipId"]
        if not isinstance(clip_id, str) or clip_id not in available or clip_id in seen:
            raise ValueError("Unknown or repeated clip identity.")
        start = edit["startUs"]
        if type(start) is not int:
            raise ValueError("Editing times must be integers.")
        parent = available[clip_id]
        if v2:
            end = edit["endUs"]
            speed = _speed(edit["speed"])
            if type(end) is not int:
                raise ValueError("Editing times must be integers.")
            frames = (end - start) * fps * speed.denominator // (1_000_000 * speed.numerator)
        else:
            frames = edit["outputFrames"]
            if type(frames) is not int:
                raise ValueError("Positive frames must be integers.")
            end = start + (frames * 1_000_000 + fps - 1) // fps
        if frames <= 0:
            raise ValueError("Clip must contain at least one output frame.")
        if (
            type(parent.get("startUs")) is not int
            or type(parent.get("endUs")) is not int
            or type(parent.get("outputFrames")) is not int
            or not parent["startUs"] <= start < end <= parent["endUs"]
            or (not v2 and frames > parent["outputFrames"])
        ):
            raise ValueError("Edits may only shorten the parent source range.")
        row = deepcopy(parent)
        row.update(startUs=start, endUs=end, outputFrames=frames, outputStartFrame=offset)
        provenance = row.get("rangeProvenance")
        if provenance is not None and not overlaps_observation(
            start,
            end,
            provenance["analysisStartUs"],
            provenance["analysisEndUs"],
            row["sourceDurationUs"],
        ):
            raise ValueError("裁切后不含原观察画面，请保留观察位置或替换镜头。")
        if v2:
            row["speed"] = deepcopy(edit["speed"])
        if v3:
            _apply_visuals(row, edit, frames)
        output.append(row)
        offset += frames
        seen.add(clip_id)
    starts = _layout(output, v3)
    for row, start_frame in zip(output, starts, strict=True):
        row["outputStartFrame"] = start_frame
    revision = deepcopy(parent_edl)
    revision.update(
        schemaVersion=REVISION_SCHEMA_V3 if v3 else REVISION_SCHEMA_V2 if v2 else REVISION_SCHEMA,
        rootReceiptSha256=root_receipt_sha,
        segments=output,
    )
    return revision


def validate_revision(
    root_edl: dict[str, Any],
    root_report: dict[str, Any],
    parent_edl: dict[str, Any],
    revision_edl: dict[str, Any],
    timelines: tuple[StoredTimeline, ...],
    root_receipt_sha: str,
) -> RenderPlan:
    """Validate the root and snapshot; caller verifies the persisted parent chain."""
    root_plan = validate_render_plan(root_edl, root_report, timelines)
    root_rows = editable_clips(root_edl, root_receipt_sha)
    root_by_id = {
        row["clipId"]: (row, clip) for row, clip in zip(root_rows, root_plan.clips, strict=True)
    }
    parent_rows = editable_clips(parent_edl, root_receipt_sha)
    # A revision cannot alter any envelope or source metadata inherited from the root.
    envelope_keys = {"schemaVersion", "rootReceiptSha256", "segments"}
    if not _same(
        {k: v for k, v in parent_edl.items() if k not in envelope_keys},
        {k: v for k, v in root_edl.items() if k not in envelope_keys},
    ):
        raise ValueError("Parent metadata differs from root.")
    if parent_edl.get("schemaVersion") == "edit-decision-v1" and not _same(parent_edl, root_edl):
        raise ValueError("Root parent must be the original decision.")
    parent_v3 = parent_edl.get("schemaVersion") == REVISION_SCHEMA_V3
    parent_starts = _layout(parent_rows, parent_v3)
    for index, row in enumerate(parent_rows):
        if row["clipId"] not in root_by_id:
            raise ValueError("Parent clip identity does not belong to root.")
        root_row, _ = root_by_id[row["clipId"]]
        if not _same(
            {k: v for k, v in row.items() if k not in _ROW_VARIABLES},
            {k: v for k, v in root_row.items() if k not in _ROW_VARIABLES},
        ):
            raise ValueError("Parent source metadata differs from root.")
        source_edit = _edit(row, parent_edl)
        if parent_v3:
            source_edit.pop("transitionIn")
            source_edit.pop("camera", None)
        expected = build_revision(root_edl, root_receipt_sha, [source_edit])["segments"][0]
        if parent_v3:
            expected["transitionIn"] = deepcopy(row["transitionIn"])
            if "camera" in row:
                Camera.read(row["camera"], row["outputFrames"])
                expected["camera"] = row["camera"]
        expected["outputStartFrame"] = parent_starts[index]
        if not _same(expected, row):
            raise ValueError("Invalid parent source range or frame mapping.")
    revision_rows = editable_clips(revision_edl, root_receipt_sha)
    rebuilt = build_revision(
        parent_edl, root_receipt_sha, [_edit(r, revision_edl) for r in revision_rows]
    )
    if not _same(rebuilt, revision_edl):
        raise ValueError("Revision differs from its permitted editing snapshot.")
    return RenderPlan(
        tuple(
            RenderClip(
                root_by_id[row["clipId"]][1].asset,
                SourceRange(row["startUs"], row["endUs"], row["sourceDurationUs"]),
                row["outputFrames"],
                _speed(row["speed"])
                if revision_edl.get("schemaVersion") in (REVISION_SCHEMA_V2, REVISION_SCHEMA_V3)
                else Fraction(1),
                Camera.read(row.get("camera"), row["outputFrames"]),
            )
            for row in revision_rows
        ),
        root_plan.fps,
        tuple(_transition(row["transitionIn"]) for row in revision_rows)
        if revision_edl.get("schemaVersion") == REVISION_SCHEMA_V3
        else (),
        tuple(row["transitionIn"]["type"] for row in revision_rows)
        if revision_edl.get("schemaVersion") == REVISION_SCHEMA_V3
        else (),
    )


def _edit(row: dict[str, Any], edl: dict[str, Any]) -> dict[str, Any]:
    schema = edl.get("schemaVersion")
    keys = (
        _EDIT_KEYS_V3
        if schema == REVISION_SCHEMA_V3
        else _EDIT_KEYS_V2
        if schema == REVISION_SCHEMA_V2
        else _EDIT_KEYS
    )
    result = {key: row.get(key) for key in keys}
    if schema == REVISION_SCHEMA_V3:
        result["camera"] = row.get("camera")
    return result


def _transition(value: Any) -> int:
    if (
        not isinstance(value, dict)
        or set(value) != {"type", "frames"}
        or type(value.get("frames")) is not int
        or not (
            (value.get("type") == "cut" and value["frames"] == 0)
            or (value.get("type") in TRANSITIONS and value["frames"] > 0)
        )
    ):
        raise ValueError(
            "Transition requires cut/0 or supported transition/positive integer frames."
        )
    return int(value["frames"])


def _layout(rows: list[dict[str, Any]], v3: bool) -> tuple[int, ...]:
    lengths: list[int] = []
    for row in rows:
        length = row.get("outputFrames")
        if type(length) is not int:
            raise ValueError("Output frames must be integers.")
        lengths.append(length)
    return output_start_frames(
        tuple(lengths),
        tuple(_transition(row.get("transitionIn")) for row in rows) if v3 else (),
    )


def _speed(value: Any) -> Fraction:
    if (
        not isinstance(value, dict)
        or set(value) != {"numerator", "denominator"}
        or type(value.get("numerator")) is not int
        or type(value.get("denominator")) is not int
        or (value["numerator"], value["denominator"]) not in ((1, 2), (1, 1), (2, 1))
    ):
        raise ValueError("Speed requires exact integer numerator/denominator 1/2, 1/1 or 2/1.")
    return Fraction(value["numerator"], value["denominator"])


def _same(left: Any, right: Any) -> bool:
    """JSON snapshot equality also preserves integer versus boolean/float types."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_same(v, right[k]) for k, v in left.items())
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _same(a, b) for a, b in zip(left, right, strict=True)
        )
    return bool(left == right)
