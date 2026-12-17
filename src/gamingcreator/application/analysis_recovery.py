"""Read-only quote for continuing never-attempted windows of a saved run."""

import json
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from typing import cast

from gamingcreator.application.analysis import planned_identity, vision_windows
from gamingcreator.application.analysis_reliability import (
    POLICY,
    POLICY_STAGE,
    digest,
    rejected_windows,
    validate_policy,
)
from gamingcreator.application.analysis_reuse import stored_identity
from gamingcreator.application.budget import BudgetLedger
from gamingcreator.application.pricing import vision_price
from gamingcreator.application.storage import (
    InvocationStatus,
    RunStatus,
    RunTaskSnapshot,
    StageStatus,
    TimelineStore,
)
from gamingcreator.application.tasks import resume_snapshot_sha256 as resume_snapshot_sha256
from gamingcreator.application.tasks import task_payload
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.models import EvidenceReference

RECOVERY_QUOTE_VERSION = "analysis-recovery-quote-v1"


def _blocked(run_id: str, message: str) -> AppError:
    return AppError("analysis.recovery_ineligible", message, ExitCode.INPUT, run_id)


async def _snapshot(store: TimelineStore, run_id: str) -> RunTaskSnapshot:
    tasks = (await store.load_task_page(limit=1, run_id=run_id)).tasks
    if len(tasks) != 1 or tasks[0].run.run_id != run_id:
        raise _blocked(run_id, "无法核对保存的运行。")
    return tasks[0]


def _inventory(
    snapshot: RunTaskSnapshot,
    windows: tuple[tuple[EvidenceReference, ...], ...],
    rejected: frozenset[str],
) -> tuple[list[str], list[str], int]:
    run_id = snapshot.run.run_id
    stages = {
        row.stage_id: row for row in snapshot.checkpoints if row.stage_id.startswith("vision-")
    }
    attempts = {
        row.stage_id
        for row in snapshot.invocations
        if row.metadata.provider == snapshot.run.configuration.analysis.provider
    }
    planned = {f"vision-{index:06d}": len(window) for index, window in enumerate(windows)}
    if not attempts <= stages.keys() <= planned.keys():
        raise _blocked(run_id, "有窗口调用缺少对应检查点或超出原计划，不能安全续跑。")
    completed = sorted(
        stage for stage, row in stages.items() if row.status == StageStatus.COMPLETED
    )
    remaining = sorted(planned.keys() - stages.keys() - attempts)
    if not remaining:
        raise _blocked(run_id, "已没有未执行的窗口可以续跑。")
    if (
        (set(completed) | rejected) != stages.keys()
        or any(stages[stage].output_hash is None for stage in completed)
        or any(
            stages[stage].status not in (StageStatus.FAILED, StageStatus.INTERRUPTED)
            or stages[stage].output_hash is not None
            for stage in rejected
        )
    ):
        raise _blocked(run_id, "保存的窗口状态不完整，不能安全续跑。")
    return completed, remaining, sum(planned[stage] for stage in remaining)


def _validate_saved_run(snapshot: RunTaskSnapshot) -> None:
    run = snapshot.run
    config = run.configuration.analysis
    validate_policy(run, snapshot.checkpoints, POLICY, False)
    checkpoints = {row.stage_id: row for row in snapshot.checkpoints}
    vision = checkpoints.get("vision")
    state = (run.status, run.error_code)
    failed_schema = state == (RunStatus.FAILED, "provider.schema")
    stopped_with_policy = (
        state
        in (
            (RunStatus.INTERRUPTED, "storage.interrupted"),
            (RunStatus.CANCELLED, "operation.cancelled"),
        )
        and POLICY_STAGE in checkpoints
    )
    if (
        not (failed_schema or stopped_with_policy)
        or stored_identity(run.configuration) != planned_identity(config)
        or sha256(run.configuration.pipeline_version.encode()).hexdigest()
        != run.configuration.pipeline_hash
        or (tariff := vision_price(config.provider, config.model, config.price_version)) is None
        or not 0 <= config.window_overlap < config.window_frames
        or not 1 <= config.max_output_tokens <= tariff.context_limit_tokens
        or config.max_requests <= 0
        or config.max_input_frames <= 0
        or not {"media", "asr"} <= checkpoints.keys()
        or any(checkpoints[stage].status != StageStatus.COMPLETED for stage in ("media", "asr"))
        or vision is None
        or vision.status not in (StageStatus.FAILED, StageStatus.INTERRUPTED, StageStatus.CANCELLED)
        or (
            failed_schema
            and (vision.status, vision.error_code) != (StageStatus.FAILED, "provider.schema")
        )
        or any(
            row.run_id != run.run_id or row.status == StageStatus.RUNNING
            for row in snapshot.checkpoints
        )
        or not run.configuration.max_cost_cny.is_finite()
        or run.configuration.max_cost_cny <= 0
    ):
        raise _blocked(run.run_id, "已保存的运行、分析阶段或费用上限不符合隔离续跑条件。")
    if any(
        row.run_id != run.run_id
        or row.status == InvocationStatus.RUNNING
        or (
            row.metadata.provider != config.provider
            and (row.stage_id != "asr" or row.metadata.usage.cost_cny != 0)
        )
        for row in snapshot.invocations
    ):
        raise _blocked(run.run_id, "调用账本含未结束或无法核对的记录，不能安全续跑。")


async def isolated_resume_quote(
    store: TimelineStore, project: Path, run_id: str
) -> dict[str, object]:
    snapshot = await _snapshot(store, run_id)
    _validate_saved_run(snapshot)
    run = snapshot.run
    config = run.configuration.analysis
    bundle = await store.load_media_bundle(run_id)
    vision = next(row for row in snapshot.checkpoints if row.stage_id == "vision")
    if (
        bundle.asset != run.asset
        or len(bundle.images) != snapshot.image_count
        or vision.input_hash != digest([frame.evidence_id for frame in bundle.images])
    ):
        raise _blocked(run_id, "抽帧与原运行或视觉检查点不一致，不能安全续跑。")
    windows = vision_windows(bundle, config)
    rejected = await rejected_windows(store, run, windows)
    completed, remaining, frames = _inventory(snapshot, windows, rejected)
    if run.error_code == "provider.schema" and not rejected:
        raise _blocked(run_id, "没有可核对的内容拒绝窗口，不能安全续跑。")
    if snapshot != await _snapshot(store, run_id):
        raise _blocked(run_id, "任务记录刚刚发生变化，请重新查看费用。")
    task = task_payload(snapshot)
    cost = cast(dict[str, object], task["cost"])
    if (
        cost["unknownAttempts"] != 0
        or type(cost["remoteFrames"]) is not int
        or task["continuationBlockers"] != []
    ):
        raise _blocked(run_id, "有未确认的成本或任务状态，不能安全续跑。")
    cap = run.configuration.max_cost_cny
    ledger = BudgetLedger(cap, config.max_requests, config.max_input_frames)
    ledger.restore(snapshot.invocations)
    price = vision_price(config.provider, config.model, config.price_version)
    assert price is not None
    minimum_reservation = price.reservation_cny(
        price.context_limit_tokens, config.max_output_tokens
    )
    if (
        ledger.requests + len(remaining) > config.max_requests
        or ledger.frames + frames > config.max_input_frames
        or ledger.committed_cny + minimum_reservation > cap
    ):
        raise _blocked(run_id, "剩余窗口超出原运行的请求、帧数或费用上限。")
    quote = {
        "schemaVersion": RECOVERY_QUOTE_VERSION,
        "runId": run_id,
        "sourceSha256": run.asset.sha256,
        "configHash": run.config_hash,
        "policyVersion": POLICY,
        "maxCostCny": str(cap),
        "remainingCny": str(cap - ledger.committed_cny),
        "cost": cost,
        "plannedWindows": len(windows),
        "completedStageIds": completed,
        "rejectedStageIds": sorted(rejected),
        "remainingStageIds": remaining,
        "remainingWindows": len(remaining),
        "remainingFrames": frames,
    }
    fingerprint = json.loads(
        json.dumps(
            {
                "quote": quote,
                "project": project.resolve().as_posix(),
                "sourcePath": run.asset.source_path.resolve().as_posix(),
                "mediaId": run.asset.media_id,
                "state": (run.status, run.error_code),
                "configuration": asdict(run.configuration),
                "checkpoints": [asdict(row) for row in snapshot.checkpoints],
                "invocations": [asdict(row) for row in snapshot.invocations],
                "windows": [[frame.evidence_id for frame in window] for window in windows],
            },
            default=str,
        )
    )
    return {**quote, "quoteSha256": digest(fingerprint)}
