"""Add one verified recording to a saved candidate pool without changing its cut."""

import re
from typing import Any

from gamingcreator.application.creation_insertions import REVISION_SCHEMA_V5, clips_for
from gamingcreator.application.creation_manifest_extension import extension_parent
from gamingcreator.application.creation_replacements import (
    build_candidate_manifest,
    candidate_manifest_sha,
)
from gamingcreator.application.storage import StoredTimeline
from gamingcreator.ui import replacement_jobs, revision_jobs


def extension_inputs(
    jobs: Any,
    project_id: str,
    root_sha: str,
    edl: dict[str, Any],
    manifest: dict[str, Any],
    timelines: tuple[StoredTimeline, ...],
    run_id: object,
) -> tuple[dict[str, Any], dict[str, Any], tuple[StoredTimeline, ...]]:
    if edl.get("sourceMode") == "manual":
        raise ValueError("手动试剪不能扩展录像来源。")
    if (
        not isinstance(run_id, str)
        or not re.fullmatch(r"[a-f0-9]{32}", run_id)
        or run_id in manifest["allowedRunIds"]
    ):
        raise ValueError("请选择尚未纳入方案的已分析录像。")
    sources = (*timelines, *replacement_jobs.project_sources(jobs, project_id, [run_id]))
    extended = build_candidate_manifest(
        root_sha, project_id, [*manifest["allowedRunIds"], run_id], sources
    )
    return extension_parent(edl, manifest, extended), extended, sources


def unchanged_edits(edl: dict[str, Any], root_sha: str) -> list[dict[str, Any]]:
    rows = revision_jobs.editable_clips(edl, root_sha)
    for row in rows:
        row.setdefault("speed", {"numerator": 1, "denominator": 1})
        row.setdefault("transitionIn", {"type": "cut", "frames": 0})
    return clips_for({"segments": rows})


def check_extension_request(request: dict[str, Any], edl: dict[str, Any], root_sha: str) -> None:
    if (
        request["clips"] != unchanged_edits(edl, root_sha)
        or request.get("replacements") != []
        or ("insertions" in request) != (edl.get("schemaVersion") == REVISION_SCHEMA_V5)
        or request.get("insertions", []) != []
        or request.keys() & {"narration", "audioMix", "subtitleOverrides", "overlays"}
    ):
        raise ValueError("纳入录像时须保留当前剪辑，保存后可继续换镜头。")


def check_extension_result(parent: dict[str, Any], result: dict[str, Any], root_sha: str) -> None:
    fields = ("clipId", "runId", "eventId", "sourceSha256", "outputStartFrame", "outputFrames")
    before = revision_jobs.editable_clips(parent, root_sha)
    after = revision_jobs.editable_clips(result, root_sha)
    if unchanged_edits(parent, root_sha) != unchanged_edits(result, root_sha) or [
        tuple(row.get(key) for key in fields) for row in before
    ] != [tuple(row.get(key) for key in fields) for row in after]:
        raise ValueError("纳入录像后剪辑与父版本不一致。")


def quote(
    jobs: Any, job_id: str, plan_id: str, run_id: str, event_id: str, clip_id: str
) -> dict[str, Any]:
    chain = revision_jobs.load_chain(jobs, job_id, plan_id, read_only=True)
    if not any(
        row["clipId"] == clip_id for row in revision_jobs.editable_clips(chain.edl, chain.root_sha)
    ):
        raise ValueError("要替换的镜头已变化，请重新选择。")
    manifest, timelines = replacement_jobs.manifest_for_chain(jobs, chain)
    _, extended, _ = extension_inputs(
        jobs, chain.project_id, chain.root_sha, chain.edl, manifest, timelines, run_id
    )
    if not any(
        row["runId"] == run_id
        and row["eventId"] == event_id
        and row["endUs"] - row["startUs"] >= 500_000
        for row in extended["candidates"]
    ):
        raise ValueError("这条搜索结果与录像分析不一致，请重新选择。")
    return {
        "projectId": chain.project_id,
        "parentJobId": job_id,
        "planId": chain.plan_id,
        "expectedParentReceiptSha256": chain.digest,
        "sourceExtensionRunId": run_id,
        "candidateManifestSha256": candidate_manifest_sha(extended),
        "replacements": [],
        "clips": unchanged_edits(chain.edl, chain.root_sha),
        **({"insertions": []} if chain.edl.get("schemaVersion") == REVISION_SCHEMA_V5 else {}),
    }
