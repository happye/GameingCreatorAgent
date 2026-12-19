"""Immutable revision chains rooted in verified creation jobs, with no client paths."""

import asyncio
import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gamingcreator.application.ad_cut import AD_ACTIONS, stale_spoken_selling_points
from gamingcreator.application.creation_editing import (
    build_revision,
    validate_revision,
)
from gamingcreator.application.creation_editing import (
    editable_clips as legacy_editable_clips,
)
from gamingcreator.application.creation_insertions import build_revision_v5, validate_revision_v5
from gamingcreator.application.creation_replacements import (
    build_candidate_manifest,
    build_revision_v4,
    candidate_manifest_sha,
    validate_revision_v4,
)
from gamingcreator.application.creation_subtitles import (
    ad_caption_fallback,
    build_narration_subtitles,
    build_subtitles,
    validate_override_text,
)
from gamingcreator.application.edit_decision import select_edit_decision
from gamingcreator.application.manual_selection import MANUAL_SOURCE
from gamingcreator.application.narration import NarrationArtifact
from gamingcreator.application.providers import CancellationContext
from gamingcreator.application.rendering import RenderPlan, validate_render_plan
from gamingcreator.application.showcase_topics import (
    candidate_source_identity,
    candidate_topic_projector,
)
from gamingcreator.application.storage import StoredTimeline
from gamingcreator.domain.creation_audio import AudioMix
from gamingcreator.domain.creation_narration import NarrationSelection
from gamingcreator.domain.creation_overlays import CreationOverlays
from gamingcreator.domain.creation_presentation import PresentationOptions
from gamingcreator.domain.creation_subtitles import SubtitleCue
from gamingcreator.infrastructure.creation_files import write_creation
from gamingcreator.infrastructure.ffmpeg_media import hash_file
from gamingcreator.infrastructure.music_library import MusicLibrary
from gamingcreator.infrastructure.overlay_assets import OverlayAsset, OverlayAssetLibrary
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.ui import narration_jobs
from gamingcreator.ui.overlay_jobs import public_asset, resolve_assets, resolve_selection
from gamingcreator.ui.publication_jobs import attach_guide_step_evidence

MAX_REVISION_ANCESTORS = 63


@dataclass
class Chain:
    root_id: str
    root_sha: str
    plan_id: str
    report: dict[str, Any]
    edl: dict[str, Any]
    plan: RenderPlan
    timelines: tuple[StoredTimeline, ...]
    project_id: str
    digest: str
    ancestry: list[dict[str, Any]]
    subtitle_overrides: list[dict[str, str]]
    audio_mix: AudioMix
    manifest: dict[str, Any] | None = None
    narration: NarrationSelection | None = None
    narration_asset: NarrationArtifact | None = None
    overlays: CreationOverlays = field(default_factory=lambda: CreationOverlays(()))
    overlay_assets: tuple[OverlayAsset, ...] = ()
    version_protection: tuple[str, ...] | None = None
    ancestor_receipts: dict[str, str] = field(default_factory=dict)


def _manual_target(
    edl: dict[str, Any],
    request: dict[str, Any],
    protection: tuple[str, ...] | None,
    overrides: list[dict[str, str]],
    audio_mix: AudioMix,
    narration: NarrationSelection | None,
    overlays: CreationOverlays,
) -> None:
    """Do not combine removal of a saved clip lock or manual caption with a swap."""
    if edl.get("sourceMode") != MANUAL_SOURCE or not request.get("replacements"):
        return
    operations = request["replacements"]
    if not isinstance(operations, list) or any(not isinstance(op, dict) for op in operations):
        raise ValueError("Invalid replacement operations.")
    for operation in operations:
        target = operation.get("targetClipId")
        if f"clip:{target}" in (protection or ()):
            raise ValueError("试剪目标镜头受保护，请先解除保护并另存版本。")
        if any(item["clipId"] == target for item in overrides):
            raise ValueError("试剪目标镜头有手写或隐藏字幕，请先核对后另存版本。")
    voice = narration
    if "narration" in request:
        voice = (
            None
            if request["narration"] is None
            else NarrationSelection.from_json(request["narration"])
        )
    if (
        voice != narration
        or ("audioMix" in request and AudioMix.from_json(request["audioMix"]) != audio_mix)
        or ("overlays" in request and CreationOverlays.from_json(request["overlays"]) != overlays)
        or request.get("subtitleOverrides", overrides) != overrides
        or (selected_protection(request, protection) or ()) != (protection or ())
    ):
        raise ValueError("手动试剪只替换中间镜头，请先单独保存声音、字幕、叠加或保护设置。")


def selected_protection(
    request: dict[str, Any], inherited: tuple[str, ...] | None
) -> tuple[str, ...] | None:
    if "versionProtection" not in request:
        return inherited
    values = request["versionProtection"]
    allowed = {"first", "order", "voice", "captions", "layers"}
    if (
        not isinstance(values, list)
        or any(
            not isinstance(item, str)
            or (item not in allowed and not re.fullmatch(r"clip:[0-9a-f]{64}", item))
            for item in values
        )
        or values != sorted(set(values))
    ):
        raise ValueError("版本保护选项无效，请重新选择。")
    return tuple(values)


def _check_protected_shots(
    flags: tuple[str, ...], before: list[dict[str, Any]], after: list[dict[str, Any]]
) -> None:
    """Keep the same saved shot at the same ordinal, not an absolute output timestamp."""
    selected = {flag[5:] for flag in flags if flag.startswith("clip:")}
    if not selected <= {row["clipId"] for row in before}:
        raise ValueError("版本保护包含不属于原版本的镜头，请重新选择。")
    cut = {"type": "cut", "frames": 0}
    normal = {"numerator": 1, "denominator": 1}
    keys = ("clipId", "runId", "sourceSha256", "startUs", "endUs", "outputFrames", "camera")

    def join(rows: list[dict[str, Any]], index: int) -> Any:
        return rows[index].get("transitionIn", cut) if index < len(rows) else cut

    for index, saved in enumerate(before):
        first = index == 0 and "first" in flags
        if not first and saved["clipId"] not in selected:
            continue
        if (
            index >= len(after)
            or any(saved.get(k) != after[index].get(k) for k in keys)
            or saved.get("speed", normal) != after[index].get("speed", normal)
            or join(before, index) != join(after, index)
            or join(before, index + 1) != join(after, index + 1)
        ):
            label = "首镜" if first else f"第 {index + 1} 镜"
            raise ValueError(f"{label}受保护，请撤销改动或取消保护。")


def check_version_protection(
    chain: Chain, request: dict[str, Any], revised: dict[str, Any]
) -> None:
    flags = selected_protection(request, chain.version_protection)
    if not flags:
        return
    before = editable_clips(chain.edl, chain.root_sha)
    after = editable_clips(revised, chain.root_sha)
    _check_protected_shots(flags, before, after)
    if "order" in flags and (
        len(before) != len(after)
        or [r["clipId"] for r in before] != [r["clipId"] for r in request["clips"]]
    ):
        raise ValueError("镜头顺序受保护，请撤销改动或取消保护。")
    if "captions" in flags:
        overrides = resolve_overrides(request, chain.subtitle_overrides, revised, chain.root_sha)
        if not chain.subtitle_overrides or any(
            r not in overrides for r in chain.subtitle_overrides
        ):
            raise ValueError("请保留原版本的字幕设置或取消保护。")
    if "voice" in flags and (
        chain.narration is None
        or ("narration" in request and request["narration"] != chain.narration.to_json())
    ):
        raise ValueError("请保留原版本的旁白或取消保护。")
    if "layers" in flags and (
        not chain.overlays.items
        or ("overlays" in request and request["overlays"] != chain.overlays.to_json())
    ):
        raise ValueError("请保留原版本的叠加图层或取消保护。")


def missing_ad_voice_evidence(chain: Chain) -> tuple[str, ...]:
    if chain.plan_id not in AD_ACTIONS or chain.narration_asset is None:
        return ()
    original: dict[str, Any] = select_edit_decision(chain.report, chain.plan_id)
    return stale_spoken_selling_points(
        chain.narration_asset.text_path.read_text(encoding="utf-8"),
        original["segments"],
        chain.edl["segments"],
    )


def resolve_audio(
    jobs: Any, request: dict[str, Any], inherited: AudioMix, frames: int | None = None
) -> AudioMix:
    mix = AudioMix.from_json(request["audioMix"]) if "audioMix" in request else inherited
    if mix.bgm is not None:
        MusicLibrary(jobs.repository).resolve(mix.bgm.track_id, mix.bgm.track_receipt_sha256)
    if mix.effect:
        if frames is not None and mix.effect.start_frame >= frames:
            raise ValueError("音效起点已超出成片，请重新定位。")
        MusicLibrary(jobs.repository).resolve(mix.effect.track_id, mix.effect.track_receipt_sha256)
    return mix


def resolve_overrides(
    request: dict[str, Any], inherited: list[dict[str, str]], edl: dict[str, Any], root_sha: str
) -> list[dict[str, str]]:
    """Resolve a complete override snapshot, filtering deleted inherited clips only."""
    ids = {row["clipId"] for row in editable_clips(edl, root_sha)}
    replacements = replacement_clip_ids(edl)
    if "subtitleOverrides" not in request:
        return [dict(item) for item in inherited if item["clipId"] in ids]
    items = request["subtitleOverrides"]
    if not isinstance(items, list):
        raise ValueError("Subtitle overrides must be an array.")
    result = []
    seen = set()
    for item in items:
        if not isinstance(item, dict) or set(item) != {"clipId", "text"}:
            raise ValueError("Subtitle overrides accept only clipId and text.")
        clip_id = item["clipId"]
        if isinstance(clip_id, str):
            clip_id = replacements.get(clip_id, clip_id)
        if not isinstance(clip_id, str) or clip_id not in ids or clip_id in seen:
            raise ValueError("Subtitle override clip identity is unknown or duplicated.")
        validate_override_text(item["text"])
        result.append({"clipId": clip_id, "text": item["text"]})
        seen.add(clip_id)
    return result


def replacement_clip_ids(edl: dict[str, Any]) -> dict[str, str]:
    """Use only the v4 operations rebuilt and validated against the real manifest."""
    if edl.get("schemaVersion") not in ("edit-decision-revision-v4", "edit-decision-revision-v5"):
        return {}
    return {row["targetClipId"]: row["newClipId"] for row in edl["replacements"]}


def _record(
    jobs: Any, job_id: str, *, pending: bool = False
) -> tuple[dict[str, Any], dict[str, Any], str]:
    directory = jobs.directory(job_id)
    state = jobs.read(directory / "status.json")
    if state["status"] != "completed" and not pending:
        raise ValueError("Revision parent must be completed")
    stored = jobs.read(directory / "request.json")
    receipt = jobs.read(directory / "result/receipt.json")
    digest = hash_file(jobs.safe(directory / "result/receipt.json"))
    canonical = json.dumps(
        {"kind": state["kind"], "request": stored["request"]}, sort_keys=True, ensure_ascii=False
    )
    if (
        state["jobId"] != job_id
        or hashlib.sha256(canonical.encode()).hexdigest() != stored["digest"]
        or receipt.get("jobId") != job_id
        or receipt.get("requestDigest") != stored["digest"]
        or (state["status"] == "completed" and state.get("resultReceiptSha256") != digest)
    ):
        raise ValueError("Revision job identity or receipt changed")
    return state, stored, digest


def revision_receipt_schema(request: dict[str, Any]) -> str:
    if "insertions" in request:
        return "creation-revision-receipt-v3"
    if "candidateManifestSha256" in request:
        return "creation-revision-receipt-v2"
    return "creation-revision-receipt-v1"


def load_chain(
    jobs: Any,
    job_id: str,
    plan_id: str | None = None,
    *,
    pending: bool = False,
    read_only: bool = False,
) -> Chain:
    """Read all ancestors, then validate from the original ready plan forward."""
    records = []
    seen = set()
    current = job_id
    for _ in range(MAX_REVISION_ANCESTORS + 1):
        if current in seen:
            raise ValueError("Revision ancestry cycle")
        seen.add(current)
        state, stored, digest = _record(jobs, current, pending=pending and current == job_id)
        records.append((current, state, stored, digest))
        if state["kind"] == "plan":
            break
        if state["kind"] != "revision":
            raise ValueError("Unsupported revision parent")
        request = stored["request"]
        if state["parentJobId"] != request["parentJobId"]:
            raise ValueError("Revision parent identity changed")
        if plan_id is None:
            plan_id = request["planId"]
        if request["planId"] != plan_id:
            raise ValueError("Revision plan identity changed")
        current = request["parentJobId"]
    else:
        raise ValueError("Revision ancestry exceeds 64 jobs")
    root_id, root_state, root_stored, root_sha = records[-1]
    jobs.verify(jobs.directory(root_id), dict(root_state))
    if root_state["projectId"] != root_stored["request"]["projectId"]:
        raise ValueError("Root project identity changed")
    report = jobs.plan_report(jobs.directory(root_id))
    if not isinstance(plan_id, str):
        raise ValueError("Expected selected root plan")
    root_edl: dict[str, Any] = select_edit_decision(report, plan_id)
    project = jobs.project(root_state["projectId"])

    async def sources() -> tuple[StoredTimeline, ...]:
        store = await SqliteTimelineStore.open(project, read_only=True)
        try:
            return tuple(
                [
                    await store.load_timeline(run, require_completed=False)
                    if report.get("sourceMode") == MANUAL_SOURCE
                    else await store.load_completed_timeline(run)
                    for run in dict.fromkeys(row["runId"] for row in root_edl["segments"])
                ]
            )
        finally:
            await store.close()

    timelines = asyncio.run(sources())
    manifest = None
    if any("candidateManifestSha256" in item[2]["request"] for item in records[:-1]):
        from gamingcreator.ui.replacement_jobs import root_sources

        timelines = root_sources(jobs, root_id)
    plan = validate_render_plan(root_edl, report, timelines)
    edl = root_edl
    protection: tuple[str, ...] | None = None
    parent_sha = root_sha
    overrides: list[dict[str, str]] = []
    audio_mix = AudioMix()
    narration: NarrationSelection | None = None
    overlays = CreationOverlays(())
    for current_id, state, stored, digest in reversed(records[:-1]):
        request = stored["request"]
        if (
            state["projectId"] != root_state["projectId"]
            or stored.get("parentReceiptSha256") != parent_sha
            or request.get("expectedParentReceiptSha256") != parent_sha
        ):
            raise ValueError("Revision parent receipt or project changed")
        directory = jobs.directory(current_id)
        receipt = jobs.read(directory / "result/receipt.json")
        is_v4 = "candidateManifestSha256" in request
        expected_schema = revision_receipt_schema(request)
        expected_files = {"revision.json", "edit-decision.json"}
        if is_v4:
            expected_files.add("candidates.json")
        if (
            receipt.get("schemaVersion") != expected_schema
            or set(receipt.get("files", {})) != expected_files
        ):
            raise ValueError("Invalid revision receipt")
        for name, expected in receipt["files"].items():
            if hash_file(jobs.safe(directory / "result" / name)) != expected:
                raise ValueError("Revision file changed")
        metadata = jobs.read(directory / "result/revision.json")
        expected_metadata = {
            "rootJobId": root_id,
            "rootPlanId": plan_id,
            "rootReceiptSha256": root_sha,
            "parentJobId": request["parentJobId"],
            "parentReceiptSha256": parent_sha,
            "edits": request["clips"],
        }
        if "subtitleOverrides" in request:
            expected_metadata["subtitleOverrides"] = request["subtitleOverrides"]
        if "audioMix" in request:
            expected_metadata["audioMix"] = request["audioMix"]
        if "narration" in request:
            expected_metadata["narration"] = request["narration"]
        if "overlays" in request:
            expected_metadata["overlays"] = request["overlays"]
        if is_v4:
            expected_metadata.update(
                candidateManifestSha256=request["candidateManifestSha256"],
                replacements=request["replacements"],
            )
        if "insertions" in request:
            expected_metadata["insertions"] = request["insertions"]
        if "sourceExtensionRunId" in request:
            expected_metadata["sourceExtensionRunId"] = request["sourceExtensionRunId"]
        _manual_target(edl, request, protection, overrides, audio_mix, narration, overlays)
        protection = selected_protection(request, protection)
        if "versionProtection" in request:
            expected_metadata["versionProtection"] = request["versionProtection"]
        if metadata != expected_metadata:
            raise ValueError("Revision metadata changed")
        revised = jobs.read(directory / "result/edit-decision.json")
        if is_v4:
            expected_manifest = manifest or build_candidate_manifest(
                root_sha, root_state["projectId"], root_stored["request"]["runIds"], timelines
            )
            parent_edl = edl
            if "sourceExtensionRunId" in request:
                from gamingcreator.ui.source_extension_jobs import (
                    check_extension_request,
                    check_extension_result,
                    extension_inputs,
                )

                check_extension_request(request, edl, root_sha)
                parent_edl, expected_manifest, timelines = extension_inputs(
                    jobs,
                    root_state["projectId"],
                    root_sha,
                    edl,
                    expected_manifest,
                    timelines,
                    request["sourceExtensionRunId"],
                )
                check_extension_result(edl, revised, root_sha)
            saved_manifest = jobs.read(directory / "result/candidates.json")
            if saved_manifest != expected_manifest or request[
                "candidateManifestSha256"
            ] != candidate_manifest_sha(expected_manifest):
                raise ValueError("Candidate manifest changed")
            manifest = expected_manifest
            validator: Any = (
                validate_revision_v5 if "insertions" in request else validate_revision_v4
            )
            if (
                edl.get("schemaVersion") == "edit-decision-revision-v5"
                and "insertions" not in request
            ):
                raise ValueError("Insertion descendants require v5.")
            plan = validator(
                parent_edl,
                revised,
                root_sha,
                parent_sha,
                request["clips"],
                request["replacements"],
                *([request["insertions"]] if "insertions" in request else []),
                manifest,
                timelines,
            )
        else:
            if manifest is not None or "sourceExtensionRunId" in request:
                raise ValueError("Replacement descendants require v4")
            if revised != build_revision(edl, root_sha, request["clips"]):
                raise ValueError("Revision differs from its saved request")
            plan = validate_revision(root_edl, report, edl, revised, timelines, root_sha)
        if protection and any(name.startswith("clip:") for name in protection):
            _check_protected_shots(
                protection, editable_clips(edl, root_sha), editable_clips(revised, root_sha)
            )
        overrides = resolve_overrides(request, overrides, revised, root_sha)
        audio_mix = resolve_audio(jobs, request, audio_mix, plan.frames)
        overlays = resolve_selection(
            OverlayAssetLibrary(jobs.repository), request, overlays, plan.frames
        )
        narration = narration_jobs.resolve(
            jobs,
            request,
            narration,
            root_state["projectId"],
            plan.frames,
            plan.fps,
            read_only=read_only,
            placement_context=(parent_sha, plan_id, root_sha, revised),
        )
        edl, parent_sha = revised, digest
    ancestry = [
        {"jobId": key, "kind": state["kind"], "planId": plan_id} for key, state, _, _ in records[1:]
    ]
    assert isinstance(plan_id, str)
    return Chain(
        root_id,
        root_sha,
        plan_id,
        report,
        edl,
        plan,
        timelines,
        root_state["projectId"],
        records[0][3],
        ancestry,
        overrides,
        audio_mix,
        manifest,
        narration,
        narration_jobs.asset(jobs, narration, root_state["projectId"], read_only=read_only)
        if narration is not None
        else None,
        overlays,
        resolve_assets(OverlayAssetLibrary(jobs.repository), overlays),
        protection,
        {key: digest for key, _, _, digest in records[1:]},
    )


def attach_saved_candidate_topics(
    chain: Chain,
    rows: list[dict[str, Any]],
    project: Callable[[dict[str, Any]], dict[str, Any] | None],
) -> None:
    """Project evidence only onto detached rows derived from an immutable manifest."""
    if chain.manifest is None or not chain.report["brief"]["mandatoryTopics"]:
        return
    root = select_edit_decision(chain.report, chain.plan_id)
    root_ids = {row["clipId"] for row in editable_clips(root, chain.root_sha)}
    candidates: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for candidate in chain.manifest["candidates"]:
        candidates[candidate_source_identity(candidate)].append(candidate)
    for row in rows:
        if row["clipId"] in root_ids:
            continue
        matches = [
            candidate
            for candidate in candidates[candidate_source_identity(row)]
            if candidate["startUs"] <= row["startUs"] < row["endUs"] <= candidate["endUs"]
        ]
        if len(matches) == 1 and (evidence := project(row)) is not None:
            row["candidateTopicEvidence"] = evidence


def editor(chain: Chain, job_id: str, *, include_candidate_topics: bool = False) -> dict[str, Any]:
    rows = editable_clips(chain.edl, chain.root_sha)
    if include_candidate_topics and chain.plan_id == "guide-evidence":
        attach_guide_step_evidence(rows, chain.timelines)
    if include_candidate_topics and chain.manifest is not None:
        attach_saved_candidate_topics(
            chain,
            rows,
            candidate_topic_projector(
                chain.timelines, chain.report["brief"]["mandatoryTopics"], plan_id=chain.plan_id
            ),
        )
    for row in rows:
        row.pop("sourcePath", None)
    narration_context = {}
    if chain.narration is not None:
        if chain.narration_asset is None:
            raise ValueError("Narration selection has no verified asset")
        narration_context = {
            "narration": chain.narration.to_json(),
            "narrationAsset": narration_jobs.public(
                chain.narration.asset_job_id, chain.narration_asset
            ),
        }
    return {
        "parentJobId": job_id,
        "planId": chain.plan_id,
        "expectedParentReceiptSha256": chain.digest,
        "rootReceiptSha256": chain.root_sha,
        "fps": chain.plan.fps,
        "targetDuration": chain.report["brief"]["targetDuration"],
        "actualDuration": chain.plan.frames / chain.plan.fps,
        "clips": rows,
        **(
            {"insertions": []}
            if chain.edl.get("schemaVersion") == "edit-decision-revision-v5"
            else {}
        ),
        "ancestry": chain.ancestry,
        "ancestorReceipts": chain.ancestor_receipts,
        **(
            {"versionProtection": list(chain.version_protection)}
            if chain.version_protection is not None
            else {}
        ),
        "subtitleOverrides": [dict(item) for item in chain.subtitle_overrides],
        "audioMix": chain.audio_mix.to_json(),
        **(
            {
                "overlays": chain.overlays.to_json(),
                "overlayAssets": [public_asset(asset) for asset in chain.overlay_assets],
            }
            if chain.overlays.items
            else {}
        ),
        **narration_context,
        **(
            {
                "candidateManifestSha256": candidate_manifest_sha(chain.manifest),
                "sourceRunIds": chain.manifest["allowedRunIds"],
            }
            if chain.manifest is not None
            else {}
        ),
    }


def save_revision(jobs: Any, directory: Path, request: dict[str, Any], chain: Chain) -> None:
    revised, manifest = prepare_revision(jobs, request, chain)
    check_version_protection(chain, request, revised)
    metadata = {
        "rootJobId": chain.root_id,
        "rootPlanId": chain.plan_id,
        "rootReceiptSha256": chain.root_sha,
        "parentJobId": request["parentJobId"],
        "parentReceiptSha256": chain.digest,
        "edits": request["clips"],
    }
    resolve_overrides(request, chain.subtitle_overrides, revised, chain.root_sha)
    if "subtitleOverrides" in request:
        metadata["subtitleOverrides"] = request["subtitleOverrides"]
    frames = revised["segments"][-1]["outputStartFrame"] + revised["segments"][-1]["outputFrames"]
    resolve_audio(jobs, request, chain.audio_mix, frames)
    narration_jobs.resolve(
        jobs,
        request,
        chain.narration,
        chain.project_id,
        frames,
        chain.plan.fps,
        placement_context=(chain.digest, chain.plan_id, chain.root_sha, revised),
    )
    resolve_selection(OverlayAssetLibrary(jobs.repository), request, chain.overlays, frames)
    if "audioMix" in request:
        metadata["audioMix"] = request["audioMix"]
    if "narration" in request:
        metadata["narration"] = request["narration"]
    if "overlays" in request:
        metadata["overlays"] = request["overlays"]
    if "versionProtection" in request:
        metadata["versionProtection"] = request["versionProtection"]
    files: dict[str, object] = {"revision.json": metadata, "edit-decision.json": revised}
    if manifest is not None:
        metadata.update(
            candidateManifestSha256=request["candidateManifestSha256"],
            replacements=request["replacements"],
        )
        files["candidates.json"] = manifest
    if "insertions" in request:
        metadata["insertions"] = request["insertions"]
    if "sourceExtensionRunId" in request:
        metadata["sourceExtensionRunId"] = request["sourceExtensionRunId"]
    jobs.safe(directory / "result")
    write_creation(
        directory / "result",
        files,
        (jobs.project(chain.project_id),),
    )
    path = directory / "result/receipt.json"
    receipt = jobs.read(path)
    receipt["schemaVersion"] = (
        "creation-revision-receipt-v3"
        if "insertions" in request
        else "creation-revision-receipt-v2"
        if manifest is not None
        else "creation-revision-receipt-v1"
    )
    jobs.save(path, receipt)


async def render_revision(
    jobs: Any, directory: Path, request: dict[str, Any], chain: Chain, watermark: str | None = None
) -> None:
    project = jobs.project(chain.project_id)
    jobs.safe(directory / "selection")
    write_creation(
        directory / "selection",
        {"plans.json": chain.report, "edit-decision.json": chain.edl},
        (project,),
    )
    mode = request.get("subtitleMode", "none")
    cues = revision_subtitles(chain, mode, ad_fallback=request.get("adCaptionFallback") is True)
    reserved = [
        index
        for index, row in enumerate(editable_clips(chain.edl, chain.root_sha))
        if any(item["clipId"] == row["clipId"] for item in chain.subtitle_overrides)
    ]
    from gamingcreator.infrastructure.asr_words import resolve_word_burn_cues

    burn_cues = await resolve_word_burn_cues(
        project,
        chain.plan,
        cues,
        request,
        reserved_clip_indexes=reserved,
        clip_run_ids=(row["runId"] for row in chain.edl["segments"]),
    )
    narration_kwargs: dict[str, Any] = {}
    if chain.narration is not None:
        narration_kwargs = {
            "narration": chain.narration,
            "narration_artifact": chain.narration_asset,
        }
    if chain.overlays.items:
        narration_kwargs["overlays"] = chain.overlays
    await jobs.render_engine(directory).render(
        chain.plan,
        directory / "result",
        (project, directory / "selection", *(clip.asset.source_path for clip in chain.plan.clips)),
        CancellationContext("revision-render", 3600),
        request["width"],
        request["height"],
        hash_file(directory / "selection/receipt.json"),
        cues,
        mode,
        audio_mix=chain.audio_mix,
        music=None
        if chain.audio_mix.bgm is None
        else MusicLibrary(jobs.repository).resolve(
            chain.audio_mix.bgm.track_id, chain.audio_mix.bgm.track_receipt_sha256
        ),
        **narration_kwargs,
        watermark=watermark,
        presentation=PresentationOptions.from_request(request),
        burn_cues=burn_cues,
    )


def prepare_revision(
    jobs: Any, request: dict[str, Any], chain: Chain
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if "candidateManifestSha256" not in request:
        if "insertions" in request or "sourceExtensionRunId" in request:
            raise ValueError("Insertion operations require a candidate manifest")
        if chain.manifest is not None or "replacements" in request:
            raise ValueError("Replacement descendants require v4")
        return build_revision(chain.edl, chain.root_sha, request["clips"]), None
    from gamingcreator.ui.replacement_jobs import manifest_for_chain

    if "replacements" not in request:
        raise ValueError("Replacement operations are required for v4")
    _manual_target(
        chain.edl,
        request,
        chain.version_protection,
        chain.subtitle_overrides,
        chain.audio_mix,
        chain.narration,
        chain.overlays,
    )
    manifest, timelines = manifest_for_chain(jobs, chain)
    parent_edl = chain.edl
    if "sourceExtensionRunId" in request:
        from gamingcreator.ui.source_extension_jobs import check_extension_request, extension_inputs

        check_extension_request(request, chain.edl, chain.root_sha)
        parent_edl, manifest, timelines = extension_inputs(
            jobs,
            chain.project_id,
            chain.root_sha,
            chain.edl,
            manifest,
            timelines,
            request["sourceExtensionRunId"],
        )
    if request["candidateManifestSha256"] != candidate_manifest_sha(manifest):
        raise ValueError("Candidate manifest changed")
    is_v5 = "insertions" in request
    if chain.edl.get("schemaVersion") == "edit-decision-revision-v5" and not is_v5:
        raise ValueError("Insertion descendants require v5.")
    builder: Any = build_revision_v5 if is_v5 else build_revision_v4
    validator: Any = validate_revision_v5 if is_v5 else validate_revision_v4
    revised = builder(
        parent_edl,
        chain.root_sha,
        chain.digest,
        request["clips"],
        request["replacements"],
        *([request["insertions"]] if is_v5 else []),
        manifest,
    )
    if "sourceExtensionRunId" in request:
        from gamingcreator.ui.source_extension_jobs import check_extension_result

        check_extension_result(chain.edl, revised, chain.root_sha)
    validator(
        parent_edl,
        revised,
        chain.root_sha,
        chain.digest,
        request["clips"],
        request["replacements"],
        *([request["insertions"]] if is_v5 else []),
        manifest,
        timelines,
    )
    return revised, manifest


def editable_clips(edl: dict[str, Any], root_sha: str) -> list[dict[str, Any]]:
    if edl.get("schemaVersion") in ("edit-decision-revision-v4", "edit-decision-revision-v5"):
        edl = {**edl, "schemaVersion": "edit-decision-revision-v3"}
    return legacy_editable_clips(edl, root_sha)


def revision_subtitles(
    chain: Chain, mode: str, *, ad_fallback: bool = False
) -> tuple[SubtitleCue, ...]:
    if mode == "none":
        return ()
    runs = {timeline.run.run_id: timeline for timeline in chain.timelines}
    overrides = {item["clipId"]: item["text"] for item in chain.subtitle_overrides}
    cues = build_subtitles(
        chain.plan,
        (),
        per_clip=(runs[row["runId"]].transcripts for row in chain.edl["segments"]),
        overrides=(
            overrides.get(row["clipId"]) for row in editable_clips(chain.edl, chain.root_sha)
        ),
    )
    if chain.narration is not None and chain.narration_asset is not None:
        speech = build_narration_subtitles(chain.plan, chain.narration, chain.narration_asset)
        cues = tuple(sorted((*cues, *speech), key=lambda cue: (cue.start, cue.end)))
    if ad_fallback and not cues:
        if chain.subtitle_overrides:
            raise ValueError("该剪辑版本已主动清空字幕，请选择无字幕或使用原方案。")
        return ad_caption_fallback(chain.plan, chain.edl, cues)
    return cues
