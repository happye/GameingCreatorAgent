"""One read of a project run: source-time events plus an optional shipped search."""

import hashlib
import json
import mimetypes
import re
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

from gamingcreator.application.acceptance_readiness import build_acceptance_readiness
from gamingcreator.application.analysis import vision_windows
from gamingcreator.application.analysis_reliability import verified_partial_events
from gamingcreator.application.analysis_reuse import stored_identity
from gamingcreator.application.browser_source_clock import runtime_clock_document
from gamingcreator.application.coverage_gap_report import build_coverage_gap_report
from gamingcreator.application.detail_query import loads_constraint, query_options
from gamingcreator.application.detail_refinement import (
    RefinementIdentity,
    RefinementSettings,
    refinement_settings_hash,
)
from gamingcreator.application.detail_refinement_budget import canonical_detail_json, payload_hash
from gamingcreator.application.inspection import InspectionView, inspection_view
from gamingcreator.application.invocation_diagnostics import invocation_failure_diagnostics
from gamingcreator.application.observation_text import FACTS_PROJECTION_VERSION, display_facts
from gamingcreator.application.pricing import VISION_PROVIDERS
from gamingcreator.application.retrieval import (
    RETRIEVAL_VERSION,
    CandidateClip,
    ProjectSearchResult,
    RetrievalMode,
)
from gamingcreator.application.retrieval_diagnostics import retrieval_diagnostics
from gamingcreator.application.search_detail_query import search_snapshot_sha256
from gamingcreator.application.storage import (
    RunStatus,
    StageStatus,
    StoredInvocation,
    StoredRun,
    StoredTimeline,
)
from gamingcreator.application.tasks import all_tasks_payload, tasks_payload
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.media import MediaAsset
from gamingcreator.domain.time import SourceInstant, SourceRange
from gamingcreator.infrastructure.detail_cost_history import refinement_cost_history
from gamingcreator.infrastructure.detail_description_feedback import (
    DescriptionFeedbackSnapshot,
    description_feedback_payload,
    read_description_feedback,
)
from gamingcreator.infrastructure.detail_query_sidecar import (
    match_refinement,
    refinement_identity_for_profile,
    refinement_settings_for_profile,
)
from gamingcreator.infrastructure.detail_refinement_sidecar import reuse_or_refuse
from gamingcreator.infrastructure.media_batch_files import MediaBatchFiles
from gamingcreator.infrastructure.proxy_media import choose_preview
from gamingcreator.infrastructure.retrieval_runtime import (
    execute_project_detail_match,
    execute_project_search,
    execute_search,
    execute_search_detail_match,
)
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.studio_materials import (
    SOURCE_SHA,
    removed_imports,
    removed_sources,
    set_import_removed,
    set_source_removed,
)
from gamingcreator.ui.media import MediaResource
from gamingcreator.ui.screen_text_search import screen_text_group_for_search

DETAIL_INSPECTION_VERSION = "actor-detail-inspection-v1"


def _refinement_payload(
    project: Path,
    timeline: StoredTimeline,
    event_id: str | None,
    settings: RefinementSettings,
    identity: RefinementIdentity,
    description_feedback: DescriptionFeedbackSnapshot | None = None,
) -> dict[str, object]:
    """Read a frozen key. Availability does not establish a compound query match."""
    payload: dict[str, object] = {
        "status": "unverified",
        "availability": "run_incomplete",
        "requestHash": None,
        "detail": None,
    }
    if timeline.run.status != RunStatus.COMPLETED:
        return payload
    if event_id is None:
        payload["availability"] = "unsupported"
        return payload
    outcome = reuse_or_refuse(project, timeline, event_id, settings=settings, identity=identity)
    payload["requestHash"] = outcome.request_hash
    payload["availability"] = (
        "reused" if outcome.reused else "missing" if outcome.request is not None else "unsupported"
    )
    if outcome.detail is not None:
        payload["payloadHash"] = payload_hash(outcome.detail)
        detail = json.loads(canonical_detail_json(outcome.detail))
        detail["unassignedEvidenceIds"] = list(outcome.detail.unassigned_evidence_ids)
        payload["detail"] = detail
        assert outcome.request_hash is not None
        payload["descriptionFeedback"] = description_feedback_payload(
            description_feedback, outcome.detail, outcome.request_hash
        )
    return payload


def _timecode(microseconds: int) -> str:
    milliseconds = microseconds // 1000
    seconds, milliseconds = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{milliseconds:03d}"


def _analysis_profile(prompt_version: str) -> str:
    if prompt_version in ("phase0-vision-v5", "phase0-vision-v6", "phase0-vision-v7"):
        return "detailed"
    if prompt_version in ("phase0-vision-v3", "phase0-vision-v4"):
        return "temporal"
    return "frame_observations"


def search_abstention_for_run(run: StoredRun) -> str | None:
    """Map non-searchable runs to the same refusal codes as NL search."""
    if run.status == RunStatus.COMPLETED:
        return None
    if run.status == RunStatus.FAILED and run.error_code == "analysis.coverage_gap":
        return "retrieval.coverage_gap"
    return "storage.run_incomplete"


def view_payload(view: InspectionView) -> dict[str, object]:

    return {
        "artifact": view.artifact,
        "runId": view.run_id,
        "runStatus": view.run_status,
        "factsProjectionVersion": FACTS_PROJECTION_VERSION,
        "timeline": [
            {
                "eventId": row.event_id,
                "startUs": row.start_us,
                "endUs": row.end_us,
                "startTimecode": _timecode(row.start_us),
                "endTimecode": _timecode(row.end_us),
                "observableFacts": list(row.facts),
                "displayFacts": list(display_facts(row.facts)),
                "uncertainty": None,
                "evidenceIds": list(row.evidence_ids),
            }
            for row in view.timeline
        ],
        "candidates": [
            {
                "rank": row.rank,
                "eventId": row.event_id,
                "candidateId": row.candidate_id,
                "startUs": row.start_us,
                "endUs": row.end_us,
                "startTimecode": _timecode(row.start_us),
                "endTimecode": _timecode(row.end_us),
                "observableFacts": list(row.facts),
                "displayFacts": list(display_facts(row.facts)),
                "uncertainty": None,
                "evidenceIds": list(row.evidence_ids),
                "score": row.score,
                "scoreKind": row.score_kind,
                "lexicalEvidence": row.lexical_evidence,
            }
            for row in view.candidates
        ],
        "abstentionReason": view.abstention_reason,
        "ordering": {
            "timeline": "source-start-time",
            "candidates": "score-then-start-time-then-id",
        },
    }


def _int(value: object) -> int:
    if type(value) is not int:
        raise AppError("retrieval.timeline_invalid", "检索候选字段无效。", ExitCode.STORAGE)
    return value


def _float(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise AppError("retrieval.timeline_invalid", "检索候选字段无效。", ExitCode.STORAGE)
    return float(value)


def _text_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise AppError("retrieval.timeline_invalid", "检索候选字段无效。", ExitCode.STORAGE)
    return tuple(str(item) for item in value)


def _candidates(document: dict[str, object], duration_us: int) -> tuple[CandidateClip, ...]:
    raw = document["candidates"]
    if not isinstance(raw, list):
        raise AppError("retrieval.timeline_invalid", "检索候选字段无效。", ExitCode.STORAGE)
    clips = []
    for item in raw:
        if not isinstance(item, dict):
            raise AppError("retrieval.timeline_invalid", "检索候选字段无效。", ExitCode.STORAGE)
        event_id = item["eventId"]
        evidence = item.get("lexicalEvidence")
        clips.append(
            CandidateClip(
                str(item["candidateId"]),
                None if event_id is None else str(event_id),
                str(item["mediaId"]),
                SourceRange(_int(item["startUs"]), _int(item["endUs"]), duration_us),
                _float(item["score"]),
                str(item["scoreKind"]),
                _text_tuple(item["evidenceIds"]),
                _text_tuple(item["observableFacts"]),
                str(item["why"]),
                None if evidence is None else str(evidence),
            )
        )
    return tuple(clips)


async def project_completed_usage(project: Path, month: str) -> dict[str, int | float]:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        return await store.completed_vision_usage(month)
    finally:
        await store.close()


async def list_project_runs(project: Path) -> tuple[tuple[str, str], ...]:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        return await store.list_runs()
    finally:
        await store.close()


def _source_has_audio(asset: MediaAsset) -> bool:
    """Official original-stream identity: whether the registered recording has an audio track."""
    return any(stream.kind == "audio" for stream in asset.streams)


def attach_run_previews(
    payload: dict[str, object], repository: Path | None, project_reference: str | None
) -> dict[str, object]:
    """给录像名单补上原片和已核代理预览地址；已有地址不覆盖，没有回执就不写代理。"""
    rows = payload.get("runs") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return payload
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        identity = {"project": project_reference or "", "run": str(row["id"])}
        video_url = "/api/media?" + urlencode(identity)
        if "videoUrl" not in row:
            row["videoUrl"] = video_url
        if "proxyUrl" in row or repository is None or not row.get("sourceSha256"):
            continue
        preview = choose_preview(
            video_url,
            repository=repository,
            source_sha256=str(row["sourceSha256"]),
            prefer_proxy=True,
        )
        row["proxyUrl"] = preview["url"] if preview["source"] == "proxy" else None
    return payload


async def project_runs_payload(
    project: Path,
    repository: Path | None = None,
    *,
    project_reference: str | None = None,
) -> dict[str, object]:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        rows: list[dict[str, object]] = []
        for run_id, status in await store.list_runs():
            run = await store.load_run(run_id)
            profile = _analysis_profile(run.configuration.analysis.vision_prompt_version)
            row = {
                "id": run_id,
                "status": status,
                "sourceName": run.asset.source_path.name,
                "sourceSha256": run.asset.sha256,
                "mediaId": run.asset.media_id,
                "durationUs": run.asset.duration_us,
                "sourceHasAudio": _source_has_audio(run.asset),
                "sourceClock": runtime_clock_document(run.asset),
                "errorCode": run.error_code,
                "searchEligible": status == RunStatus.COMPLETED.value,
                "completedEligible": status == RunStatus.COMPLETED.value,
                "preparedPreview": status != RunStatus.COMPLETED.value
                and any(
                    stage.stage_id == "media" and stage.status == StageStatus.COMPLETED
                    for stage in await store.load_checkpoints(run_id)
                ),
                "analysisKind": "temporal"
                if profile in ("temporal", "detailed")
                else "frame_observations",
                "analysisProfile": profile,
                "analysisModel": run.configuration.analysis.model,
                "analysisKey": hashlib.sha256(
                    json.dumps(
                        stored_identity(run.configuration), sort_keys=True, default=str
                    ).encode()
                ).hexdigest(),
            }
            if repository is not None or project_reference is not None:
                attach_run_previews(
                    {"runs": [row]}, repository, project_reference or str(project.resolve())
                )
            rows.append(row)
        return {"runs": rows}
    finally:
        await store.close()


def attach_material_visibility(project: Path, payload: dict[str, object]) -> dict[str, object]:
    hidden = removed_sources(project)
    imports = removed_imports(project)
    if not hidden and not imports:
        return payload
    by_run = {run_id: batch for batch, run_id in imports}
    names: dict[str, str] = {}
    rows = payload.get("runs")
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            if row.get("sourceSha256") in hidden:
                row["removed"] = True
            if row.get("id") in by_run:
                row["removed"] = True
                row["removedImport"] = by_run[row["id"]]
                names[row["id"]] = row["sourceName"]
    if hidden:
        payload["removedSources"] = sorted(hidden)
    if imports:
        for batch in {batch for batch, run_id in imports if run_id not in names}:
            try:
                plan, _, _ = MediaBatchFiles(project, batch).load()
                names.update({item.run_id: item.video.name for item in plan.items})
            except (OSError, ValueError, AppError):
                # A damaged batch must not prevent restoring the other imports.
                continue
        payload["removedImports"] = [
            {"batchId": batch, "runId": run_id, "sourceName": names.get(run_id, run_id)}
            for batch, run_id in sorted(imports)
        ]
    return payload


def change_studio_import(
    project: Path, batch_id: str, run_id: str, removed: bool
) -> dict[str, object]:
    # A frozen plan without a database must remain untouched for first-start recovery.
    if not (project / "timeline.sqlite3").is_file():
        raise AppError(
            "input.import", "请先从导入记录继续准备，项目登记后即可移除。", ExitCode.INPUT
        )
    if not all(re.fullmatch(r"[0-9a-f]{32}", key) for key in (batch_id, run_id)):
        raise AppError("input.import", "导入记录标识无效。", ExitCode.INPUT)
    if removed or (batch_id, run_id) not in removed_imports(project):
        try:
            plan, _, _ = MediaBatchFiles(project, batch_id).load()
            if not any(item.run_id == run_id for item in plan.items):
                raise ValueError("Wrong batch")
        except (OSError, ValueError, AppError):
            raise AppError("input.import", "无法核对本项目的导入记录。", ExitCode.INPUT) from None
    set_import_removed(project, batch_id, run_id, removed)
    return {"batchId": batch_id, "runId": run_id, "removed": removed}


async def change_studio_material(
    project: Path, source_sha256: str, removed: bool
) -> dict[str, object]:
    if not SOURCE_SHA.fullmatch(source_sha256):
        raise AppError("input.source", "素材身份无效。", ExitCode.INPUT)
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        if not await store.has_registered_source(source_sha256):
            raise AppError("input.source", "这个项目没有这段素材。", ExitCode.INPUT)
    finally:
        await store.close()
    set_source_removed(project, source_sha256, removed)
    return {"sourceSha256": source_sha256, "removed": removed}


def _ranked_view(timeline: StoredTimeline, ids: set[str], reference: str) -> dict[str, object]:
    """Return only the ranked events, projected from the same verified timeline as the ranking."""
    run = timeline.run
    identity = {"project": reference, "run": run.run_id}
    events = [row for row in timeline.events if row.event_id in ids]
    thumbs = {row.evidence_ids[0] for row in events if row.evidence_ids}
    return {
        "runId": run.run_id,
        "media": {
            "id": run.asset.media_id,
            "durationUs": run.asset.duration_us,
            "sha256": run.asset.sha256,
            "videoUrl": "/api/media?" + urlencode(identity),
        },
        "timeline": [
            {
                "eventId": row.event_id,
                "startUs": row.source_range.start_us,
                "endUs": row.source_range.end_us,
                "displayFacts": list(display_facts(row.observable_facts)),
                "evidenceIds": list(row.evidence_ids),
            }
            for row in events
        ],
        "evidence": [
            {
                "id": item.evidence_id,
                "kind": item.kind,
                "url": "/api/evidence?" + urlencode({**identity, "id": item.evidence_id}),
            }
            for item in timeline.evidence
            if item.kind == "image" and item.evidence_id in thumbs
        ],
    }


async def project_search_payload(
    project: Path,
    run_ids: list[str],
    query: str,
    repository: Path,
    *,
    mode: RetrievalMode = "hybrid",
    top_k: int = 10,
    project_reference: str,
    detail_profile: str | None = None,
    include_screen_text: bool = False,
    include_candidate_views: bool = False,
) -> dict[str, object]:
    views: dict[str, dict[str, object]] = {}

    def collect(timelines: tuple[StoredTimeline, ...], result: ProjectSearchResult) -> None:
        matches: dict[str, set[str]] = {}
        for item in result.candidates:
            ids = matches.setdefault(item.run_id, set())
            if item.clip.event_id is not None:
                ids.add(item.clip.event_id)
        for timeline in timelines:
            run_id = timeline.run.run_id
            if run_id in matches:
                views[run_id] = _ranked_view(timeline, matches[run_id], project_reference)

    document = await execute_project_search(
        project,
        run_ids,
        query,
        repository,
        mode=mode,
        top_k=top_k,
        detail_profile=detail_profile,
        on_ranked=collect if include_candidate_views else None,
    )
    payload: dict[str, object] = {
        **document,
        "project": project_reference,
        "searchSha256": search_snapshot_sha256(document),
    }
    if include_candidate_views:
        payload["candidateViews"] = views
    if include_screen_text:
        payload = {
            **payload,
            **(await screen_text_group_for_search(project, run_ids, query, repository)),
        }
    return payload


async def search_detail_payload(
    project: Path,
    search_id: str,
    search_sha256: str,
    manifest: str,
    *,
    profile: str,
    project_reference: str,
) -> dict[str, object]:
    document = await execute_search_detail_match(
        project, search_id, search_sha256, manifest, profile=profile
    )
    return {**document, "project": project_reference}


async def project_detail_payload(
    project: Path,
    run_ids: list[str],
    manifest: str,
    *,
    profile: str,
    limit: int,
    offset: int,
    status: str,
    snapshot: str | None,
    project_reference: str,
) -> dict[str, object]:
    document = await execute_project_detail_match(
        project,
        run_ids,
        manifest,
        profile=profile,
        limit=limit,
        offset=offset,
        status=status,
        snapshot=snapshot,
    )
    return {**document, "project": project_reference}


async def project_tasks_payload(
    project: Path,
    *,
    limit: int = 100,
    offset: int = 0,
    run_id: str | None = None,
    project_reference: str | None = None,
    include_next_command: bool = False,
) -> dict[str, object]:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        payload = await tasks_payload(
            store,
            limit=limit,
            offset=offset,
            run_id=run_id,
            include_next_command=include_next_command,
            batch_project=project if run_id is not None else None,
        )
        payload["project"] = project_reference if project_reference is not None else str(project)
        return payload
    finally:
        await store.close()


async def project_acceptance_readiness_payload(
    project: Path,
    *,
    limit: int | None = None,
    offset: int = 0,
    project_reference: str | None = None,
) -> dict[str, object]:
    """Read-only acceptance readiness for the workbench; never claims pass.

    Without an explicit page the summary reads every saved task.
    """
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        if limit is None and offset == 0:
            tasks_document = await all_tasks_payload(store)
        else:
            tasks_document = await tasks_payload(
                store, limit=100 if limit is None else limit, offset=offset
            )
        reference = project_reference if project_reference is not None else str(project)
        return build_acceptance_readiness(tasks_document, project=reference)
    finally:
        await store.close()


async def project_coverage_gap_report_payload(
    project: Path,
    *,
    limit: int = 100,
    offset: int = 0,
    coverage: str | None = None,
    project_reference: str | None = None,
) -> dict[str, object]:
    """Read-only coverage-gap report for the workbench; never clears gaps or picks A/B/D."""
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        tasks_document = await tasks_payload(store, limit=limit, offset=offset)
        reference = project_reference if project_reference is not None else str(project)
        coverage_path = Path(coverage) if coverage else None
        report = build_coverage_gap_report(
            tasks_document,
            project=project,
            coverage=coverage_path,
        )
        report["project"] = reference
        report["page"] = {
            key: tasks_document[key] for key in ("offset", "limit", "total", "hasMore")
        }
        return report
    finally:
        await store.close()


async def registered_media(
    project: Path, run_id: str, evidence_id: str | None = None
) -> MediaResource:
    """Resolve database identities, never a client file path."""
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        if evidence_id is None:
            run = await store.load_run(run_id)
            path, digest = run.asset.source_path, run.asset.sha256
        else:
            evidence = await store.load_evidence_reference(run_id, evidence_id)
            if evidence is None:
                raise AppError("input.evidence", "这个运行没有该证据。", ExitCode.INPUT, run_id)
            path, digest = evidence.artifact_path, evidence.sha256
            if not path.resolve().is_relative_to(project.resolve()):
                raise AppError("storage.integrity", "证据路径校验失败。", ExitCode.STORAGE)
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if not mime.startswith(("video/", "image/", "audio/")):
            mime = "application/octet-stream"
        return MediaResource(path, digest, mime)
    finally:
        await store.close()


def cost_payload(invocations: tuple[StoredInvocation, ...]) -> dict[str, object]:
    known, unknown = Decimal(0), 0
    for invocation in invocations:
        metadata, usage = invocation.metadata, invocation.metadata.usage
        if (
            usage.cost_cny is None
            or usage.cost_status.value == "unverified"
            or metadata.provider in VISION_PROVIDERS
            and not metadata.price_version
        ):
            unknown += 1
        else:
            known += usage.cost_cny
    return {
        "knownCny": str(known),
        "unknownAttempts": unknown,
        "status": "unverified" if unknown else "estimated",
    }


async def inspect_run(
    project: Path,
    run_id: str,
    query: str,
    repository: Path,
    *,
    mode: RetrievalMode = "hybrid",
    top_k: int = 10,
    project_reference: str | None = None,
    detail_profile: str = "v1",
    partial: bool = False,
) -> dict[str, object]:
    """Read events from SQLite, then search only when that run is already completed."""
    refinement_identity = refinement_identity_for_profile(detail_profile)
    artifact = str((project / "timeline.sqlite3").resolve())
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        run = await store.load_run(run_id)
        timeline = await store.load_timeline(
            run_id, require_completed=run.status == RunStatus.COMPLETED
        )
        partial_payload: dict[str, object] = {}
        if partial:
            if run.status != RunStatus.FAILED or run.error_code != "analysis.coverage_gap":
                raise AppError(
                    "retrieval.partial_unavailable",
                    "这条录像没有可核验的部分分析。",
                    ExitCode.INPUT,
                )
            bundle = await store.load_media_bundle(run_id)
            windows = vision_windows(bundle, run.configuration.analysis)
            events, unverified_windows = await verified_partial_events(
                store,
                timeline,
                windows,
                await store.vision_stage_event_ids(run_id, in_response_order=True),
            )
            partial_payload = {
                "partialCoverage": {
                    "verifiedWindows": len(windows) - len(unverified_windows),
                    "plannedWindows": len(windows),
                },
                "unverifiedWindows": unverified_windows,
            }
            timeline = replace(timeline, events=events)
        reuse_sources = await store.window_reuse_sources(run_id)
    finally:
        await store.close()
    candidates: tuple[CandidateClip, ...] = ()
    abstention = search_abstention_for_run(timeline.run)
    if abstention is None and query.strip():
        document = await execute_search(
            project,
            run_id,
            query,
            repository,
            top_k=top_k,
            mode=mode,
            # Just fully verified above; execute_search re-checks the run record (TD005).
            verified_timeline=timeline if timeline.run.status == RunStatus.COMPLETED else None,
        )
        candidates = _candidates(document, timeline.run.asset.duration_us)
        reason = document["abstentionReason"]
        abstention = None if reason is None else str(reason)
    view = inspection_view(timeline, candidates, artifact, abstention_reason=abstention)
    payload = view_payload(view)
    payload.update(partial_payload)
    if reuse_sources:
        payload["visionWindowReuse"] = [
            {"sourceRunId": source_run_id, "windows": count}
            for source_run_id, count in reuse_sources
        ]
    identity = {"project": project_reference or str(project.resolve()), "run": run_id}
    asset = timeline.run.asset
    profile = _analysis_profile(timeline.run.configuration.analysis.vision_prompt_version)
    event_tags = {event.event_id: event.mechanic_tags for event in timeline.events}
    event_uncertainty = {event.event_id: event.uncertainty for event in timeline.events}
    settings = refinement_settings_for_profile(detail_profile)
    description_feedback = read_description_feedback(project)
    refinements = {
        event.event_id: _refinement_payload(
            project, timeline, event.event_id, settings, refinement_identity, description_feedback
        )
        for event in timeline.events
    }
    rows = payload["timeline"]
    assert isinstance(rows, list)
    for row in rows:
        row["mechanicTags"] = list(event_tags[row["eventId"]])
        row["uncertainty"] = event_uncertainty[row["eventId"]]
        row["detailRefinement"] = refinements[row["eventId"]]
    candidate_rows = payload["candidates"]
    assert isinstance(candidate_rows, list)
    for row in candidate_rows:
        row["uncertainty"] = event_uncertainty.get(row["eventId"])
        row["detailRefinement"] = (
            refinements[row["eventId"]]
            if row["eventId"] is not None
            else _refinement_payload(project, timeline, None, settings, refinement_identity)
        )
    video_url = "/api/media?" + urlencode(identity)
    preview = choose_preview(
        video_url, repository=repository, source_sha256=asset.sha256, prefer_proxy=True
    )
    payload.update(
        {
            "media": {
                "id": asset.media_id,
                "name": asset.source_path.name,
                "durationUs": asset.duration_us,
                "sourceHasAudio": _source_has_audio(asset),
                "sourceClock": runtime_clock_document(asset),
                "sha256": asset.sha256,
                "videoUrl": video_url,
                # 只在回执有效时给出代理地址；是否自动选用由工作台按首次打开规则决定。
                "proxyUrl": preview["url"] if preview["source"] == "proxy" else None,
            },
            "evidence": [
                {
                    "id": item.evidence_id,
                    "kind": item.kind,
                    "startUs": item.source_time.time_us
                    if isinstance(item.source_time, SourceInstant)
                    else item.source_time.start_us,
                    "endUs": item.source_time.time_us
                    if isinstance(item.source_time, SourceInstant)
                    else item.source_time.end_us,
                    "url": "/api/evidence?" + urlencode({**identity, "id": item.evidence_id}),
                }
                for item in timeline.evidence
            ],
            "transcripts": [
                {
                    "startUs": item.source_range.start_us,
                    "endUs": item.source_range.end_us,
                    "text": item.text,
                    "uncertainty": item.uncertainty,
                }
                for item in timeline.transcripts
            ],
            "stages": [
                {
                    "id": stage.stage_id,
                    "status": stage.status.value,
                    "errorCode": stage.error_code,
                }
                for stage in timeline.checkpoints
            ],
            "invocationFailures": invocation_failure_diagnostics(timeline.invocations),
            "cost": cost_payload(timeline.invocations),
            "detailQueryOptions": query_options(),
            "retrievalVersion": RETRIEVAL_VERSION,
            "detailRefinementProfile": {
                "profile": detail_profile,
                "version": DETAIL_INSPECTION_VERSION,
                "settingsHash": refinement_settings_hash(settings),
                "schemaVersion": refinement_identity.schema_version,
                "promptVersion": refinement_identity.prompt_version,
                "promptHash": refinement_identity.prompt_hash,
                "provider": refinement_identity.provider,
                "requestedModel": refinement_identity.requested_model,
            },
            "configHash": timeline.run.config_hash,
            "retrievalDiagnostics": retrieval_diagnostics(
                view,
                project=identity["project"],
                query=query,
                mode=mode,
                requested_top_k=top_k,
                media_id=asset.media_id,
                media_sha256=asset.sha256,
                duration_us=asset.duration_us,
                config_hash=timeline.run.config_hash,
                retrieval_version=RETRIEVAL_VERSION,
                evidence=timeline.evidence,
            ),
            "analysisKind": "temporal"
            if profile in ("temporal", "detailed")
            else "frame_observations",
            "analysisProfile": profile,
            "query": query,
            "mode": mode,
            "errorCode": timeline.run.error_code,
            "searchEligible": timeline.run.status == RunStatus.COMPLETED,
            "completedEligible": timeline.run.status == RunStatus.COMPLETED,
        }
    )
    return payload


async def match_details(
    project: Path, run_id: str, event_id: str, manifest: str, *, profile: str
) -> dict[str, object]:
    """Match explicit positive conditions against an exact saved key, without writes."""
    try:
        constraint = loads_constraint(manifest)
    except ValueError:
        raise AppError("input.detail_query", "复合条件格式或词表无效。", ExitCode.INPUT) from None
    refinement_identity_for_profile(profile)
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        timeline = await store.load_timeline(run_id, require_completed=True)
    finally:
        await store.close()
    if not any(event.event_id == event_id for event in timeline.events):
        raise AppError("input.detail_event", "当前运行没有这个片段。", ExitCode.INPUT, run_id)
    return match_refinement(project, timeline, event_id, constraint, profile=profile, save=False)


async def detail_costs(project: Path, run_id: str) -> dict[str, object]:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        await store.load_run(run_id)
    finally:
        await store.close()
    return refinement_cost_history(project, run_id)
