"""Repair settled rejected windows in a separate Studio analysis run."""

from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from pathlib import Path

from gamingcreator.application.analysis import (
    AnalysisPorts,
    AnalyzeOutcome,
    planned_identity,
    run_new_analysis,
    vision_windows,
)
from gamingcreator.application.analysis_recovery import resume_snapshot_sha256
from gamingcreator.application.analysis_reliability import (
    DIRECTED_GAP_FILL_PROPOSAL,
    POLICY,
    rejected_windows,
    validate_policy,
    verified_reused_events,
)
from gamingcreator.application.analysis_reuse import find_matches, stored_identity
from gamingcreator.application.budget import BudgetLedger
from gamingcreator.application.inputs import PreparedAnalyze
from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004
from gamingcreator.application.storage import RunStatus, StoredRun, WindowReuse
from gamingcreator.application.tasks import task_payload
from gamingcreator.application.window_segments import (
    digest,
    fingerprint,
    reusable_window_digest,
    reuse_window_key,
    supports_cross_run_reuse,
)
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.time import SourceInstant
from gamingcreator.infrastructure import analysis_runtime
from gamingcreator.infrastructure.deepseek_vision import vision_prompt_fingerprint
from gamingcreator.infrastructure.entitlement_usage import admit_workspace_analysis
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.local_asr import LocalAsrProvider
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.ui.analysis_window_reuse import saved_window_origin

REPAIR_STATE_VERSION = "analysis-gap-repair-v1"


def _cannot_repair(run_id: str, message: str) -> AppError:
    return AppError("analysis.repair_unavailable", message, ExitCode.INPUT, run_id)


def repair_run_id(_project: Path, run_id: str) -> str:
    # The database already scopes each identifier to a project. Moving it must
    # still find the existing child before another quote can be issued.
    return digest([DIRECTED_GAP_FILL_PROPOSAL, run_id])[:32]


@dataclass(frozen=True, slots=True)
class RepairPlan:
    source: StoredRun
    child: str
    quote: str
    cap: Decimal
    frames: int
    targets: list[dict[str, str | int]]
    window_hashes: dict[str, str]
    origins: dict[str, WindowReuse]


async def _plan(
    store: SqliteTimelineStore, project: Path, source: StoredRun, child: str
) -> RepairPlan:
    run_id, config = source.run_id, source.configuration.analysis
    if (
        source.status != RunStatus.FAILED
        or source.error_code != "analysis.coverage_gap"
        or not supports_cross_run_reuse(config)
        or config.model != "deepseek-flash"
        or config.price_version != DEEPSEEK_FLASH_20261004.version
        or config.vision_prompt_hash != vision_prompt_fingerprint(config.vision_prompt_version)
        or stored_identity(source.configuration) != planned_identity(config)
    ):
        raise _cannot_repair(run_id, "这条分析记录没有可单独补做的已拒绝窗口。")
    timeline = await store.load_timeline(run_id, require_completed=False)
    validate_policy(source, timeline.checkpoints, POLICY, False)
    matches = await find_matches(
        store, source.asset.sha256, stored_identity(source.configuration), exclude=run_id
    )
    if any(item.same_settings and item.status == RunStatus.COMPLETED for item in matches):
        raise _cannot_repair(run_id, "当前项目已有同一录像和配置的完整分析，可直接选用该版本。")
    bundle = await store.load_media_bundle(run_id)
    windows = vision_windows(bundle, config)
    rejected = await rejected_windows(store, source, windows)
    if not rejected or len(rejected) == len(windows):
        raise _cannot_repair(run_id, "需要同时有已核验的成功窗口与已拒绝的窗口。")
    events = await store.vision_stage_event_ids(run_id, in_response_order=True)
    target_run = replace(source, run_id=child)
    origins: dict[str, WindowReuse] = {}
    hashes: dict[str, str] = {}
    targets: list[dict[str, str | int]] = []
    frames = 0
    for index, window in enumerate(windows):
        stage = f"vision-{index:06d}"
        if stage in rejected:
            first, last = window[0].source_time, window[-1].source_time
            assert isinstance(first, SourceInstant) and isinstance(last, SourceInstant)
            targets.append(
                {
                    "stageId": stage,
                    "startUs": first.time_us,
                    "endUs": last.time_us + 1,
                    "frames": len(window),
                }
            )
            frames += len(window)
            hashes[stage] = reusable_window_digest(window)
            continue
        key = fingerprint(reuse_window_key(source, window))
        origin = saved_window_origin(timeline, stage, events.get(stage, ()), key)
        if origin is None:
            raise _cannot_repair(run_id, "仍有未处理或无法核验的窗口，先处理原分析。")
        await verified_reused_events(store, target_run, window, origin, {run_id: timeline})
        origins[stage] = origin
    pricing = DEEPSEEK_FLASH_20261004
    cap = pricing.reservation_cny(pricing.context_limit_tokens, config.max_output_tokens) * len(
        targets
    )
    snapshot = (await store.load_task_page(limit=1, run_id=run_id)).tasks[0]
    quote = digest(
        [
            DIRECTED_GAP_FILL_PROPOSAL,
            project.resolve().as_posix(),
            child,
            resume_snapshot_sha256(snapshot),
            str(cap),
            targets,
            hashes,
            {stage: asdict(origin) for stage, origin in origins.items()},
        ]
    )
    return RepairPlan(source, child, quote, cap, frames, targets, hashes, origins)


async def _child_run(store: SqliteTimelineStore, child: str) -> StoredRun | None:
    try:
        return await store.load_run(child)
    except AppError as error:
        if error.code != "storage.run_missing":
            raise
        return None


async def get_repair_state(
    store: SqliteTimelineStore, project: Path, run_id: str
) -> dict[str, object]:
    source = await store.load_run(run_id)
    child_id = repair_run_id(project, run_id)
    descriptor = {
        "schemaVersion": REPAIR_STATE_VERSION,
        "runId": run_id,
        "sourceSha256": source.asset.sha256,
        "repairRunId": child_id,
    }
    child = await _child_run(store, child_id)
    if child is not None:
        if child.asset != source.asset or child.configuration.repair_source_run_id != run_id:
            raise _cannot_repair(run_id, "补分析版本的素材身份无法核对。")
        snapshot = (await store.load_task_page(limit=1, run_id=child_id)).tasks[0]
        return {
            **descriptor,
            "status": child.status.value,
            "maxCostCny": str(child.configuration.max_cost_cny),
            "task": task_payload(snapshot, project=project),
        }
    plan = await _plan(store, project, source, child_id)
    return {
        **descriptor,
        "status": "ready",
        "quoteSha256": plan.quote,
        "maxCostCny": str(plan.cap),
        "targets": plan.targets,
    }


async def execute_gap_repair(
    project: Path,
    repository: Path,
    run_id: str,
    quote_sha256: str,
    confirmed_max_cny: Decimal,
) -> AnalyzeOutcome:

    analysis_runtime.require_project_space(project)
    store = await SqliteTimelineStore.open(project)
    try:
        source = await store.load_run(run_id)
        child = repair_run_id(project, run_id)
        if await _child_run(store, child) is not None:
            raise _cannot_repair(run_id, "已有补分析版本，请查看该任务的结果或账本。")
        plan = await _plan(store, project, source, child)
        if plan.quote != quote_sha256 or plan.cap != confirmed_max_cny:
            raise _cannot_repair(run_id, "窗口或费用已变化，请重新核对并确认。")
        config = source.configuration.analysis
        prepared = PreparedAnalyze(source.asset.source_path, project, config, plan.cap, None)
        ledger = BudgetLedger(plan.cap, len(plan.targets), plan.frames)
        asr = LocalAsrProvider(repository, analysis_runtime.pinned_asr_settings(repository))
        ports = AnalysisPorts(
            FfmpegMediaProcessor(repository),
            asr,
            analysis_runtime.vision_for_run(store, ledger, config.price_version, max_attempts=1),
            store,
            asr.describe_request,
            admit=lambda run, asset: admit_workspace_analysis(repository, project, run, asset),
            offline_origins=plan.origins,
            repair_windows=plan.window_hashes,
            repair_source_run_id=run_id,
        )
        return await run_new_analysis(prepared, ports, source.asset, project, run_id=child)
    finally:
        await store.close()
