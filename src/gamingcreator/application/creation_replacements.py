"""Pure candidate snapshots and source-bound replacement revisions.

Callers verify the root and every preceding ancestor before validating a v4 step.
Filesystem bytes and receipt publication remain the caller's responsibility.
"""

import json
from copy import deepcopy
from dataclasses import fields, is_dataclass
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from typing import Any

from gamingcreator.application.browser_source_clock import build_source_clock
from gamingcreator.application.creation_editing import build_revision, editable_clips
from gamingcreator.application.rendering import RenderClip, RenderPlan, allowed_source_range
from gamingcreator.application.storage import RunStatus, StoredTimeline
from gamingcreator.domain.camera import Camera
from gamingcreator.domain.time import SourceInstant, SourceRange

REVISION_SCHEMA_V4 = "edit-decision-revision-v4"


def _project(value: Any) -> Any:
    if isinstance(value, Fraction):
        return [value.numerator, value.denominator]
    if isinstance(value, SourceInstant):
        return {"type": "SourceInstant", "time": [value.time_us, value.duration_us]}
    if isinstance(value, SourceRange):
        return [value.start_us, value.end_us, value.duration_us]
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _project(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, (list, tuple)):
        return [_project(item) for item in value]
    if isinstance(value, dict):
        return {key: _project(item) for key, item in value.items()}
    return value


def _canonical(value: Any) -> bytes:
    return json.dumps(
        _project(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def _sha(value: Any) -> str:
    return sha256(_canonical(value)).hexdigest()


def _digest(value: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(c not in "0123456789abcdef" for c in value)
    ):
        raise ValueError("Invalid receipt digest.")


def _unique(items: Any, key: str) -> list[Any]:
    rows = sorted(items, key=lambda row: getattr(row, key))
    if len({getattr(row, key) for row in rows}) != len(rows):
        raise ValueError("Duplicate timeline identity.")
    return rows


def timeline_fingerprint(timeline: StoredTimeline) -> str:
    """Hash content and source clocks; exclude invocation accounting and stage state."""
    run = timeline.run
    asset = _project(run.asset)
    asset["streams"] = _project(_unique(run.asset.streams, "index"))
    return _sha(
        {
            "run_id": run.run_id,
            "status": run.status,
            "config_hash": run.config_hash,
            "pipeline_version": run.configuration.pipeline_version,
            "pipeline_hash": run.configuration.pipeline_hash,
            "asset": asset,
            "events": _project(_unique(timeline.events, "event_id")),
            "evidence": _project(_unique(timeline.evidence, "evidence_id")),
            "transcripts": sorted((_project(t) for t in timeline.transcripts), key=_canonical),
        }
    )


def build_candidate_manifest(
    root_receipt_sha: str,
    project_id: str,
    allowed_run_ids: list[str],
    timelines: tuple[StoredTimeline, ...],
) -> dict[str, Any]:
    _digest(root_receipt_sha)
    if (
        not isinstance(project_id, str)
        or not project_id
        or not allowed_run_ids
        or any(not isinstance(run, str) or not run for run in allowed_run_ids)
        or len(set(allowed_run_ids)) != len(allowed_run_ids)
    ):
        raise ValueError("Invalid project or selected runs.")
    runs = {t.run.run_id: t for t in timelines}
    if len(runs) != len(timelines) or set(runs) != set(allowed_run_ids):
        raise ValueError("Timelines must exactly match selected root runs.")
    fingerprints = {}
    candidates = []
    for run_id in sorted(runs):
        timeline = runs[run_id]
        if timeline.run.status != RunStatus.COMPLETED:
            raise ValueError("Candidate run must be Completed.")
        fingerprint = timeline_fingerprint(timeline)
        fingerprints[run_id] = fingerprint
        asset = timeline.run.asset
        evidence = {e.evidence_id: e for e in timeline.evidence}
        for event in sorted(timeline.events, key=lambda e: e.event_id):
            if (
                event.run_id != run_id
                or event.media_id != asset.media_id
                or (event.source_range.duration_us != asset.duration_us)
                or any(
                    e not in evidence or evidence[e].media_id != asset.media_id
                    for e in event.evidence_ids
                )
            ):
                raise ValueError("Candidate event or evidence has foreign source identity.")
            candidates.append(
                {
                    "candidateId": _sha([root_receipt_sha, fingerprint, event.event_id]),
                    "runId": run_id,
                    "eventId": event.event_id,
                    "mediaId": asset.media_id,
                    "sourceSha256": asset.sha256,
                    "sourcePath": str(asset.source_path),
                    "sourceDurationUs": asset.duration_us,
                    "startUs": event.source_range.start_us,
                    "endUs": event.source_range.end_us,
                    "evidenceIds": list(event.evidence_ids),
                    "scriptDraft": "；".join(event.observable_facts),
                    "uncertainty": event.uncertainty,
                }
            )
    return {
        "schemaVersion": "creation-candidates-v1",
        "rootReceiptSha256": root_receipt_sha,
        "projectId": project_id,
        "allowedRunIds": sorted(allowed_run_ids),
        "runFingerprints": fingerprints,
        "candidates": candidates,
    }


def candidate_manifest_sha(manifest: dict[str, Any]) -> str:
    """Canonical content digest, distinct from an on-disk receipt file digest."""
    return _sha(manifest)


def _manual_swap(
    rows: list[dict[str, Any]],
    edits: list[dict[str, Any]],
    operations: dict[str, str],
    candidates: dict[str, dict[str, Any]],
    *,
    parent: dict[str, Any],
) -> None:
    """A first hand-picked replacement is one same-source, equal-length middle shot."""
    if parent.get("sourceMode") != "manual":
        return
    if parent.get("schemaVersion") == REVISION_SCHEMA_V4 and not operations:
        return  # Normal v4 trim/reorder/delete, still constrained by the verified parent.
    if len(operations) != 1 or [r["clipId"] for r in rows] != [e["clipId"] for e in edits]:
        raise ValueError("手动试剪每次只能按原顺序替换一个中间镜头。")
    target, candidate_id = next(iter(operations.items()))
    position = next(i for i, row in enumerate(rows) if row["clipId"] == target)
    if not 0 < position < len(rows) - 1:
        raise ValueError("手动试剪须保留前后镜头。")
    left, middle, right = rows[position - 1 : position + 2]
    if (
        left["runId"] != right["runId"]
        or left["sourceSha256"] != right["sourceSha256"]
        or left["sourceSha256"] == middle["sourceSha256"]
        or left["endUs"] > right["startUs"]
    ):
        raise ValueError("手动试剪需要同一录像的前后镜头和另一录像的中间镜头。")
    cut = {"type": "cut", "frames": 0}
    normal = {"numerator": 1, "denominator": 1}
    for i, (prior, edit) in enumerate(zip(rows, edits, strict=True)):
        if (
            edit["speed"] != prior.get("speed", normal)
            or edit["transitionIn"] != prior.get("transitionIn", cut)
            or (abs(i - position) <= 1 and edit["speed"] != normal)
            or (i in (position, position + 1) and edit["transitionIn"] != cut)
            or (i != position and any(edit[k] != prior[k] for k in ("startUs", "endUs")))
        ):
            raise ValueError("手动试剪须保留其余区间，窗口内使用原速，替换镜头前后直接切换。")
    original, new = rows[position], edits[position]
    previous = [
        c
        for c in candidates.values()
        if c["runId"] == original["runId"]
        and c["sourceSha256"] == original["sourceSha256"]
        and c["startUs"] <= original["startUs"] < original["endUs"] <= c["endUs"]
        and ("eventId" not in original or c["eventId"] == original["eventId"])
    ]
    if len(previous) != 1:
        raise ValueError("手动试剪原中镜须完整落在唯一的已分析区间。")
    candidate = candidates.get(candidate_id)
    if (
        not candidate
        or not candidate.get("evidenceIds")
        or candidate["runId"] != original["runId"]
        or candidate["sourceSha256"] != original["sourceSha256"]
        or candidate["eventId"] == previous[0]["eventId"]
        or type(new["startUs"]) is not int
        or type(new["endUs"]) is not int
        or new["endUs"] - new["startUs"] != original["endUs"] - original["startUs"]
        or (new["startUs"] < original["endUs"] and new["endUs"] > original["startUs"])
    ):
        raise ValueError("手动试剪需要同一录像中有证据、等长且不重叠的另一段。")


def build_revision_v4(
    parent_edl: dict[str, Any],
    root_receipt_sha: str,
    parent_receipt_sha: str,
    clips: list[dict[str, Any]],
    replacements: list[dict[str, Any]],
    manifest: dict[str, Any],
) -> dict[str, Any]:
    _digest(root_receipt_sha)
    _digest(parent_receipt_sha)
    if (
        manifest.get("schemaVersion") != "creation-candidates-v1"
        or manifest.get("rootReceiptSha256") != root_receipt_sha
    ):
        raise ValueError("Candidate manifest belongs to another root.")
    parent = deepcopy(parent_edl)
    if parent.get("schemaVersion") == REVISION_SCHEMA_V4:
        if parent.get("candidateManifestSha256") != candidate_manifest_sha(manifest):
            raise ValueError("Descendants must retain the parent's candidate manifest.")
        parent["schemaVersion"] = "edit-decision-revision-v3"
    rows = editable_clips(parent, root_receipt_sha)
    if (
        not isinstance(clips, list)
        or not clips
        or any(
            not isinstance(c, dict)
            or set(c) - {"camera"} != {"clipId", "startUs", "endUs", "speed", "transitionIn"}
            for c in clips
        )
    ):
        raise ValueError("Replacement edits require exact v3 clip fields.")
    ids = [c["clipId"] for c in clips]
    if (
        any(not isinstance(i, str) for i in ids)
        or len(set(ids)) != len(ids)
        or not set(ids) <= {r["clipId"] for r in rows}
    ):
        raise ValueError("Clips must be a unique ordered parent subset.")
    if not isinstance(replacements, list) or any(
        not isinstance(r, dict)
        or set(r) != {"targetClipId", "candidateId"}
        or not isinstance(r["targetClipId"], str)
        or not isinstance(r["candidateId"], str)
        for r in replacements
    ):
        raise ValueError("Invalid replacement operations.")
    targets = [r["targetClipId"] for r in replacements]
    if len(set(targets)) != len(targets) or not set(targets) <= set(ids):
        raise ValueError("Replacement targets must occur exactly once in clips.")
    candidates = {c["candidateId"]: c for c in manifest["candidates"]}
    operations = {r["targetClipId"]: r["candidateId"] for r in replacements}
    _manual_swap(rows, clips, operations, candidates, parent=parent_edl)
    edits = deepcopy(clips)
    new_ids = {}
    for index, clip in enumerate(edits):
        target = clip["clipId"]
        if target not in operations:
            continue
        candidate_id = operations[target]
        if candidate_id not in candidates or _canonical(clip["speed"]) != _canonical(
            {"numerator": 1, "denominator": 1}
        ):
            raise ValueError("Replacement requires a known candidate and speed 1x.")
        candidate = candidates[candidate_id]
        row = deepcopy(candidate)
        row.pop("candidateId")
        row.update(clipId=target, outputFrames=1, outputStartFrame=0)
        rows = [row if r["clipId"] == target else r for r in rows]
        clip["transitionIn"] = {"type": "cut", "frames": 0}
        if index + 1 < len(edits):
            edits[index + 1]["transitionIn"] = {"type": "cut", "frames": 0}
        new_ids[target] = _sha(
            [
                "replacement-v1",
                root_receipt_sha,
                parent_receipt_sha,
                target,
                candidate_id,
                clip["startUs"],
                clip["endUs"],
            ]
        )
    parent["segments"] = rows
    result = build_revision(parent, root_receipt_sha, edits)
    for row in result["segments"]:
        target = row["clipId"]
        if target in new_ids:
            row.update(clipId=new_ids[target], replacesClipId=target)
    intervals = [(r["sourceSha256"], r["startUs"], r["endUs"]) for r in result["segments"]]
    if len(set(intervals)) != len(intervals):
        raise ValueError("Duplicate source interval.")
    result.update(
        schemaVersion=REVISION_SCHEMA_V4,
        candidateManifestSha256=candidate_manifest_sha(manifest),
        replacements=[{**r, "newClipId": new_ids[r["targetClipId"]]} for r in replacements],
    )
    return result


def validate_revision_v4(
    parent_edl: dict[str, Any],
    revision_edl: dict[str, Any],
    root_receipt_sha: str,
    parent_receipt_sha: str,
    clips: list[dict[str, Any]],
    replacements: list[dict[str, Any]],
    manifest: dict[str, Any],
    timelines: tuple[StoredTimeline, ...],
) -> RenderPlan:
    """Validate one step after the caller has verified its entire parent chain."""
    expected_manifest = build_candidate_manifest(
        root_receipt_sha, manifest["projectId"], manifest["allowedRunIds"], timelines
    )
    if _canonical(expected_manifest) != _canonical(manifest):
        raise ValueError("Candidate manifest differs from actual timelines.")
    rebuilt = build_revision_v4(
        parent_edl, root_receipt_sha, parent_receipt_sha, clips, replacements, manifest
    )
    if _canonical(rebuilt) != _canonical(revision_edl):
        raise ValueError("Replacement revision differs from its saved request.")
    runs = {t.run.run_id: t for t in timelines}
    rendered = []
    swapped = {operation["newClipId"] for operation in rebuilt["replacements"]}
    for row in rebuilt["segments"]:
        timeline = runs.get(row["runId"])
        if timeline is None:
            raise ValueError("Unknown replacement source.")
        asset = timeline.run.asset
        manual = rebuilt.get("sourceMode") == "manual"
        _validate_source(row, timeline, manual=manual)
        if manual and row["clipId"] in swapped:
            _require_visual_witness(row, timeline)
        rendered.append(
            RenderClip(
                asset,
                SourceRange(row["startUs"], row["endUs"], asset.duration_us),
                row["outputFrames"],
                Fraction(row["speed"]["numerator"], row["speed"]["denominator"]),
                Camera.read(row.get("camera"), row["outputFrames"]),
            )
        )
    return RenderPlan(
        tuple(rendered),
        rebuilt["fpsNumerator"],
        tuple(r["transitionIn"]["frames"] for r in rebuilt["segments"]),
        tuple(r["transitionIn"]["type"] for r in rebuilt["segments"]),
    )


def _validate_source(row: dict[str, Any], timeline: StoredTimeline, *, manual: bool) -> None:
    """The caller rebuilt this row from a validated parent and an exact edit request."""
    asset = timeline.run.asset
    expected: dict[str, Any] = {
        "mediaId": asset.media_id,
        "sourceSha256": asset.sha256,
        "sourcePath": str(asset.source_path),
        "sourceDurationUs": asset.duration_us,
    }
    if manual:
        clock = build_source_clock(asset)
        if (
            clock is None
            or not clock.video_start_us <= row["startUs"] < row["endUs"] <= clock.video_end_us
        ):
            raise ValueError("Manual source is outside its video clock.")
    if manual and row.get("sourceMode") == "manual":
        # build_revision only trims within the verified parent. A hand-picked
        # interval has no event or evidence even when its source is analysed.
        if "eventId" in row or "replacesClipId" in row or "rangeProvenance" in row:
            raise ValueError("Manual source cannot claim event provenance.")
        expected.update(evidenceIds=[], scriptDraft="")
    else:
        event = next((e for e in timeline.events if e.event_id == row.get("eventId")), None)
        if event is None or (manual and not event.evidence_ids):
            raise ValueError("Unknown replacement source.")
        expected.update(
            evidenceIds=list(event.evidence_ids),
            scriptDraft="；".join(event.observable_facts),
            uncertainty=event.uncertainty,
        )
        allowed = allowed_source_range(row, event, timeline)
        if not allowed.start_us <= row["startUs"] < row["endUs"] <= allowed.end_us:
            raise ValueError("Replacement source binding is invalid.")
    if any(_canonical(row.get(k)) != _canonical(v) for k, v in expected.items()):
        raise ValueError("Replacement source binding is invalid.")


def _require_visual_witness(row: dict[str, Any], timeline: StoredTimeline) -> None:
    """Only a newly proposed B needs a live witness; later trim edits may exclude it."""
    event = next(e for e in timeline.events if e.event_id == row["eventId"])
    if event.modality == "audio" or not any(
        frame.kind == "image"
        and frame.evidence_id in event.evidence_ids
        and isinstance(frame.source_time, SourceInstant)
        and frame.source_time.duration_us == timeline.run.asset.duration_us
        and row["startUs"] <= frame.source_time.time_us < row["endUs"]
        for frame in timeline.evidence
    ):
        raise ValueError("手动试剪新中镜内没有对应事件的画面采样帧。")
