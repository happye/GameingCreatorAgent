"""Saved task progress and conservative cost views; no media or model work."""

import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from gamingcreator.application.analysis_reliability import (
    digest,
    directed_gap_fill_inventory,
    load_coverage_document,
)
from gamingcreator.application.coverage_gap_report import resolve_run_coverage_path
from gamingcreator.application.pricing import VISION_PROVIDERS, supported_vision, vision_price
from gamingcreator.application.providers import CostStatus
from gamingcreator.application.storage import (
    InvocationStatus,
    RunStatus,
    RunTaskSnapshot,
    StageStatus,
    TimelineStore,
)
from gamingcreator.domain.errors import AppError, ExitCode

TASKS_VERSION = "material-tasks-v2"

_USER_DECISIONS = ("A_retain_gaps", "B_directed_gap_fill", "D_defer")


def build_coverage_gap_task_summary(project: Path | None, run_id: str) -> dict[str, Any]:
    """Compact inert gap summary for a task row; never marks cleared or chooses B."""
    summary: dict[str, Any] = {
        "coverageLoaded": False,
        "coveragePath": None,
        "rejectedStageIds": [],
        "rejectedWindows": [],
        "rejectedCount": 0,
        "completedEligible": False,
        "coverageGapsCleared": False,
        "optionChosen": None,
        "userDecisionsPending": list(_USER_DECISIONS),
    }
    if project is None or not run_id:
        return summary
    coverage_path = resolve_run_coverage_path(project, run_id)
    if coverage_path is None:
        return summary
    inventory: dict[str, Any] = directed_gap_fill_inventory(load_coverage_document(coverage_path))
    rejected = list(inventory.get("allowedRejectedStageIds") or [])
    summary.update(
        {
            "coverageLoaded": True,
            "coveragePath": str(coverage_path.resolve()),
            "rejectedStageIds": rejected,
            "rejectedCount": len(rejected),
            "rejectedWindows": inventory["rejectedWindows"],
            "completedEligible": inventory.get("completedEligible") is True,
        }
    )
    if summary["completedEligible"] is True:
        raise AssertionError("coverage gap summary must not report completedEligible")
    if summary["coverageGapsCleared"] is not False or summary["optionChosen"] is not None:
        raise AssertionError("coverage gap summary must stay uncleared and unchosen")
    return summary


def _reservation(details: str | None) -> tuple[int, Decimal] | None:
    try:
        data = json.loads(details or "{}")
        frames, value = data["inputFrames"], data["reservationCny"]
        if type(frames) is not int or frames < 0 or not isinstance(value, str):
            return None
        amount = Decimal(value)
        if not amount.is_finite() or amount <= 0:
            return None
        return frames, amount
    except (ValueError, TypeError, KeyError, ArithmeticError):
        return None


def resume_snapshot_sha256(snapshot: RunTaskSnapshot) -> str:
    return digest(json.loads(json.dumps(asdict(snapshot), default=str)))


def batch_quote_sha256(project: Path, snapshot: RunTaskSnapshot, task: dict[str, object]) -> str:
    """Bind one reviewed item to its displayed terms and original task.

    The task-page read is metadata-only, not an integrity check or consent.
    File content is still checked by normal resume before provider use.
    """
    return digest(
        {
            "schemaVersion": "analysis-batch-quote-v1",
            "project": str(project.resolve()),
            "snapshot": resume_snapshot_sha256(snapshot),
            "mediaId": snapshot.run.asset.media_id,
            "terms": {
                key: task[key]
                for key in (
                    "runId",
                    "sourceSha256",
                    "sourceName",
                    "configHash",
                    "configuration",
                    "progress",
                    "cost",
                    "phase",
                    "runStatus",
                    "continuationBlockers",
                    "nextAction",
                    "requiresRetryConfirmation",
                )
            },
        }
    )


def _analysis_issue(snapshot: RunTaskSnapshot) -> str | None:
    if snapshot.run.error_code not in ("provider.schema", "analysis.coverage_gap"):
        return None
    for item in reversed(snapshot.invocations):
        if item.error_code != "provider.schema" or not item.stage_id.startswith("vision-"):
            continue
        try:
            number = int(item.stage_id.removeprefix("vision-")) + 1
            details = json.loads(item.metadata.execution_details or "{}")
        except (ValueError, TypeError):
            continue
        error = details.get("schemaError") if isinstance(details, dict) else None
        reason = "模型返回的画面记录不完整"
        if error == "invalid_observation":
            count = len(details.get("acceptedIds", []))
            reason = f"这组有记录无法核实，已保留其中 {count} 条有效记录"
        if error == "event_frame_boundaries":
            reason = "模型给出的动作起止帧无效"
            detail = details.get("schemaDetail")
            if (
                isinstance(detail, dict)
                and type(detail.get("startUs")) is int
                and detail.get("endUs") == detail["startUs"] + 1
            ):
                reason = "模型把同一帧当成了动作的起点和终点"
        return f"第 {number} 段，{reason}。其他已分析的画面已保存。"
    return None


def task_payload(
    snapshot: RunTaskSnapshot, *, project: Path | None = None, include_next_command: bool = False
) -> dict[str, object]:
    run, checkpoints = snapshot.run, snapshot.checkpoints
    config = run.configuration.analysis
    completed = {row.stage_id for row in checkpoints if row.status == StageStatus.COMPLETED}
    model_started = bool(snapshot.invocations) or any(
        row.stage_id != "media" for row in checkpoints
    )
    coverage_gap = run.status == RunStatus.FAILED and run.error_code == "analysis.coverage_gap"
    phase = (
        "completed"
        if run.status == RunStatus.COMPLETED
        else "analysis_coverage_gap"
        if coverage_gap
        else "analysis_incomplete"
        if model_started
        else "media_prepared"
        if "media" in completed
        else "preparation_incomplete"
    )
    labels = {
        "completed": "分析已完成",
        "analysis_coverage_gap": (
            "有片段需要补分析"
            if config.vision_prompt_version == "phase0-vision-v7"
            else "分析保留覆盖缺口，未获完整资格"
        ),
        "analysis_incomplete": "分析未完成",
        "media_prepared": "素材已保存，等待分析",
        "preparation_incomplete": "素材准备未完成",
    }
    if config.schema_version == 2:
        stride = config.window_frames - config.window_overlap
        windows = (
            1 + (max(0, snapshot.image_count - config.window_frames) + stride - 1) // stride
            if snapshot.image_count
            else 0
        )
        frames = snapshot.image_count + config.window_overlap * max(0, windows - 1)
    else:
        windows, frames = int(snapshot.image_count > 0), min(snapshot.image_count, 5)
    coverage = (
        windows <= config.max_requests and frames <= config.max_input_frames
        if "media" in completed
        else None
    )
    known = Decimal(0)
    unknown = 0
    reserved = Decimal(0)
    reservation_complete = True
    remote_requests = 0
    remote_frames = 0
    frames_complete = True
    for invocation in snapshot.invocations:
        metadata, usage = invocation.metadata, invocation.metadata.usage
        is_remote = metadata.provider in VISION_PROVIDERS
        cost_unknown = (
            usage.cost_cny is None
            or usage.cost_status == CostStatus.UNVERIFIED
            or (is_remote and not metadata.price_version)
        )
        if cost_unknown:
            unknown += 1
        else:
            assert usage.cost_cny is not None
            known += usage.cost_cny
        if is_remote:
            remote_requests += 1
            reservation = _reservation(metadata.execution_details)
            if reservation is None:
                frames_complete = False
                if cost_unknown:
                    reservation_complete = False
            else:
                remote_frames += reservation[0]
                if cost_unknown:
                    reserved += reservation[1]
        elif cost_unknown:
            # No upper bound is recorded for an unpriced non-DeepSeek invocation.
            reservation_complete = False
    retry_confirmation = (
        run.status != RunStatus.COMPLETED
        and "vision" not in completed
        and any(
            item.metadata.provider in VISION_PROVIDERS
            and item.stage_id not in completed
            and (
                item.status
                in (
                    InvocationStatus.RUNNING,
                    InvocationStatus.INTERRUPTED,
                    InvocationStatus.COMPLETED,
                )
                or item.metadata.usage.cost_cny is None
            )
            for item in snapshot.invocations
        )
    )
    commitment = known + reserved if reservation_complete else None
    next_action = (
        None
        if phase in ("completed", "analysis_coverage_gap")
        else "prepare_media"
        if not model_started and config.schema_version == 2 and "media" not in completed
        else "analyze"
    )
    blockers = []
    if coverage_gap:
        blockers.append("coverage_gap")
    if run.error_code == "storage.integrity":
        blockers.append("material_integrity")
    if retry_confirmation:
        blockers.append("explicit_retry_required")
    if config.schema_version == 1 and run.status in (
        RunStatus.FAILED,
        RunStatus.CANCELLED,
        RunStatus.INTERRUPTED,
    ):
        blockers.append("legacy_stopped")
    if coverage is False and next_action == "analyze":
        blockers.append("coverage_limit")
    if not supported_vision(config.provider, config.model, config.price_version):
        blockers.append("unsupported_cli_provider")
    search_eligible = run.status == RunStatus.COMPLETED
    if config.vision_prompt_version == "phase0-vision-v7" and phase == "analysis_incomplete":
        if any(
            row.stage_id.startswith("vision-") and row.error_code == "provider.schema"
            for row in checkpoints
        ):
            labels[phase] = "部分片段需要补分析"
        elif any(stage.startswith("vision-") for stage in completed):
            labels[phase] = "已完成部分片段"
    payload: dict[str, object] = {
        "runId": run.run_id,
        "runStatus": str(run.status),
        "phase": phase,
        "phaseLabel": labels[phase],
        "searchEligible": search_eligible,
        "completedEligible": True if search_eligible else False,
        "sourceName": run.asset.source_path.name,
        "durationUs": run.asset.duration_us,
        "sourceSha256": run.asset.sha256,
        "configHash": run.config_hash,
        "errorCode": run.error_code,
        **({"analysisIssue": issue} if (issue := _analysis_issue(snapshot)) else {}),
        "integrityCheck": "not_requested",
        "imageCount": snapshot.image_count,
        "audioCount": snapshot.audio_count,
        "eventCount": snapshot.event_count,
        "transcriptCount": snapshot.transcript_count,
        "configuration": {
            "analysis": asdict(config),
            "pipelineVersion": run.configuration.pipeline_version,
            "pipelineHash": run.configuration.pipeline_hash,
            "requiredStages": list(run.configuration.required_stages),
            "maxCostCny": str(run.configuration.max_cost_cny),
        },
        "progress": {
            "requiredCompleted": sum(
                stage in completed for stage in run.configuration.required_stages
            ),
            "requiredTotal": len(run.configuration.required_stages),
            "completedVisionWindows": sum(
                row.stage_id.startswith("vision-") and row.status == StageStatus.COMPLETED
                for row in checkpoints
            ),
            "plannedWindows": windows if "media" in completed else None,
            "plannedUploadFrames": frames if "media" in completed else None,
            "coverageFits": coverage,
        },
        "stages": [
            {
                "id": row.stage_id,
                "status": str(row.status),
                "attempt": row.attempt,
                "errorCode": row.error_code,
            }
            for row in checkpoints
        ],
        "cost": {
            "scope": "base_analysis",
            "knownCny": str(known),
            "unknownAttempts": unknown,
            "knownUnknownReservationCny": str(reserved),
            "unknownReservationCny": str(reserved) if reservation_complete else None,
            "reservationRecordsComplete": reservation_complete,
            "committedCny": str(commitment) if commitment is not None else None,
            "remainingCny": str(run.configuration.max_cost_cny - commitment)
            if commitment is not None
            else None,
            "remoteRequests": remote_requests,
            "remoteFrames": remote_frames if frames_complete else None,
            "billingConfirmed": False,
        },
        "nextAction": next_action,
        "continuationBlockers": blockers,
        "requiresRetryConfirmation": retry_confirmation,
        "humanQualityGate": None,
    }
    if coverage_gap:
        payload["coverageGapSummary"] = build_coverage_gap_task_summary(project, run.run_id)
    if any(stage.startswith("project-copy-") for stage in completed):
        payload["copiedAnalysis"] = True
    price = vision_price(config.provider, config.model, config.price_version)
    if price is not None:
        calls = [
            i.metadata.usage
            for i in snapshot.invocations
            if i.metadata.provider in VISION_PROVIDERS
        ]
        pricing = {
            "model": config.model,
            "version": price.version,
            "inputRate": str(price.peak_uncached_input_per_million),
            "outputRate": str(price.peak_output_per_million),
            "cachedRate": str(price.peak_cached_input_per_million),
            "offInputRate": str(price.offpeak_uncached_input_per_million),
            "offOutputRate": str(price.offpeak_output_per_million),
            "offCachedRate": str(price.offpeak_cached_input_per_million),
        }
        if calls and all(u.input_tokens is not None and u.output_tokens is not None for u in calls):
            pricing["inputTokens"] = str(sum(u.input_tokens or 0 for u in calls))
            pricing["outputTokens"] = str(sum(u.output_tokens or 0 for u in calls))
        if not calls and coverage and windows and phase == "media_prepared":
            pricing["onePassCeiling"] = str(
                windows
                * price.reservation_cny(price.context_limit_tokens, config.max_output_tokens)
            )
        payload["pricing"] = pricing
    if include_next_command:
        payload["nextCommand"] = (
            [
                "gamingcreator",
                "prepare-media" if next_action == "prepare_media" else "analyze",
                str(run.asset.source_path),
                "--project",
                str(project.resolve()),
                "--resume",
                run.run_id,
            ]
            if project is not None and next_action is not None and not blockers
            else None
        )
    return payload


def _page_rows(document: dict[str, object]) -> list[object]:
    rows = document.get("tasks")
    return list(rows) if isinstance(rows, list) else []


async def all_tasks_payload(store: TimelineStore, *, page_size: int = 200) -> dict[str, object]:
    """Read every saved task page into one document for whole-project summaries."""
    document = await tasks_payload(store, limit=page_size)
    rows = _page_rows(document)
    while document.get("hasMore") is True:
        document = await tasks_payload(store, limit=page_size, offset=len(rows))
        page = _page_rows(document)
        if not page:
            break
        rows.extend(page)
    raw_total = document.get("total")
    total = raw_total if type(raw_total) is int else len(rows)
    return {
        **document,
        "tasks": rows,
        "total": total,
        "offset": 0,
        "limit": len(rows),
        "hasMore": len(rows) < total,
    }


async def estimate_from_history(store: TimelineStore, target: RunTaskSnapshot) -> dict[str, str]:
    """Only count same-project runs with fully priced calls under the same settings."""
    from gamingcreator.application.analysis_reuse import stored_identity

    identity = stored_identity(target.run.configuration)
    try:
        history = await store.load_task_page(limit=40)
    except AppError as error:
        if error.code != "storage.invalid":
            raise
        # The estimate is optional. Batch dispatch still checks all prior charges.
        return {"historyUnavailable": "true"}
    paid = Decimal(0)
    count = frames = 0
    for item in history.tasks:
        if (
            item.run.status != RunStatus.COMPLETED
            or stored_identity(item.run.configuration) != identity
        ):
            continue
        cost = cast(dict[str, Any], task_payload(item)["cost"])
        if cost["unknownAttempts"] or not cost["remoteFrames"]:
            continue
        count += 1
        frames += cost["remoteFrames"]
        paid += Decimal(cost["knownCny"])
    if not frames or not paid:
        return {}
    planned = cast(dict[str, int], task_payload(target)["progress"])["plannedUploadFrames"]
    return {
        "referenceRuns": str(count),
        "referenceFrames": str(frames),
        "referenceEstimate": str((paid * planned / frames).quantize(Decimal("0.00001"))),
    }


async def tasks_payload(
    store: TimelineStore,
    *,
    limit: int = 100,
    offset: int = 0,
    run_id: str | None = None,
    include_next_command: bool = False,
    batch_project: Path | None = None,
) -> dict[str, object]:
    if (
        type(limit) is not int
        or not 1 <= limit <= 200
        or type(offset) is not int
        or not 0 <= offset <= 1_000_000
        or (run_id is not None and not run_id.strip())
    ):
        raise AppError(
            "input.tasks", "任务页大小须为1–200，偏移为0–1000000，任务ID不能为空。", ExitCode.INPUT
        )
    if run_id is not None and offset != 0:
        raise AppError("input.tasks", "单项任务查看不接受分页偏移。", ExitCode.INPUT)
    page = await store.load_task_page(limit=limit, offset=offset, run_id=run_id)
    rows = []
    for item in page.tasks:
        task = task_payload(
            item, project=getattr(store, "project", None), include_next_command=include_next_command
        )
        if batch_project is not None and run_id is not None and item.run.run_id == run_id:
            task["batchQuoteSha256"] = batch_quote_sha256(batch_project, item, task)
            pricing = task.get("pricing")
            if isinstance(pricing, dict) and pricing.get("onePassCeiling"):
                pricing.update(await estimate_from_history(store, item))
        rows.append(task)
    return {
        "schemaVersion": TASKS_VERSION,
        "tasks": rows,
        "total": page.total,
        "offset": page.offset,
        "limit": page.limit,
        "hasMore": run_id is None and page.offset + len(page.tasks) < page.total,
        "ordering": "created-time-descending-then-run-id",
        "snapshotOnly": True,
    }
