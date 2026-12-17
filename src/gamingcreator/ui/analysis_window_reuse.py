"""Reuse verified windows, with separate consent for previously unsent windows."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Never

from gamingcreator.application.analysis import (
    AnalysisPorts,
    AnalyzeOutcome,
    planned_identity,
    resume_analysis,
    vision_windows,
)
from gamingcreator.application.analysis_recovery import resume_snapshot_sha256
from gamingcreator.application.analysis_reliability import (
    verified_reused_events,
    window_event_digest,
)
from gamingcreator.application.analysis_reuse import paid_calls, stored_identity
from gamingcreator.application.budget import BudgetLedger
from gamingcreator.application.inputs import PreparedAnalyze
from gamingcreator.application.pricing import vision_price
from gamingcreator.application.providers import (
    CancellationContext,
    CostStatus,
    ProviderCapabilities,
    VisionRequest,
)
from gamingcreator.application.storage import (
    InvocationStatus,
    RunStatus,
    RunTaskSnapshot,
    StageStatus,
    StoredRun,
    StoredTimeline,
    WindowReuse,
)
from gamingcreator.application.window_segments import (
    digest,
    fingerprint,
    reusable_window_digest,
    reuse_window_key,
    supports_cross_run_reuse,
)
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.models import EvidenceReference
from gamingcreator.domain.time import SourceInstant
from gamingcreator.infrastructure import analysis_runtime
from gamingcreator.infrastructure.deepseek_vision import (
    MAX_IMAGE_WIDTH_V5,
    MAX_IMAGES_V3,
    vision_prompt_fingerprint,
)
from gamingcreator.infrastructure.entitlement_usage import admit_workspace_analysis
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.local_asr import LocalAsrProvider
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.window_segment_cache import WindowSegmentCache


def _unavailable(run_id: str, message: str) -> AppError:
    return AppError("analysis.reuse_unavailable", message, ExitCode.INPUT, run_id)


@dataclass(frozen=True, slots=True)
class ReusePlan:
    target: StoredRun
    snapshot_sha256: str
    total: int
    origins: dict[str, WindowReuse]
    missing: tuple[dict[str, int | str], ...]
    missing_hashes: dict[str, str]

    @property
    def quote_sha256(self) -> str | None:
        if not self.total or self.total != len(self.origins):
            return None
        return digest(
            {
                "snapshot": self.snapshot_sha256,
                "origins": {stage: asdict(origin) for stage, origin in self.origins.items()},
            }
        )


def _gap(
    number: int, target: StoredRun, window: tuple[EvidenceReference, ...]
) -> dict[str, int | str]:
    first, last = window[0].source_time, window[-1].source_time
    assert isinstance(first, SourceInstant) and isinstance(last, SourceInstant)
    return {
        "number": number,
        "firstSampleUs": first.time_us,
        "lastSampleUs": last.time_us,
        "frames": len(window),
        "fingerprint": fingerprint(reuse_window_key(target, window)),
    }


async def _history(store: SqliteTimelineStore, plan: ReusePlan) -> tuple[int | None, bool]:
    # Origin candidates alone omit runs with no completed windows, precisely where
    # a timeout may have left costs unresolved. Never promote a read failure to zero.
    count = 0
    target = plan.target
    clean = True
    config = target.configuration.analysis
    try:
        runs = await store.same_source_invocations(target.asset.sha256)
        if not any(run == target for run, _ in runs):
            return None, False
        for run, attempts in runs:
            if stored_identity(run.configuration) != stored_identity(target.configuration):
                continue
            if run.status == RunStatus.COMPLETED or run.error_code == "storage.integrity":
                clean = False
            for item in attempts:
                metadata = item.metadata
                if item.stage_id == "asr" and metadata.provider != config.provider:
                    continue
                # A changed frame or unreadable origin does not undo an earlier call.
                if item.stage_id not in plan.origins or run.run_id == target.run_id:
                    clean = False
                cost = metadata.usage.cost_cny
                if (
                    item.status in (InvocationStatus.INTERRUPTED, InvocationStatus.RUNNING)
                    or metadata.provider != config.provider
                    or metadata.price_version != config.price_version
                    or cost is None
                    or not cost.is_finite()
                    or cost < 0
                    or metadata.usage.cost_status == CostStatus.UNVERIFIED
                ):
                    count += 1
    except (AppError, ValueError, OSError, ArithmeticError):
        return None, False
    return count, clean


async def missing_preview(
    store: SqliteTimelineStore, project: Path, plan: ReusePlan
) -> tuple[dict[str, object], dict[str, str] | None]:
    """Keep the evidence hash distinct from consent to a bounded, single pass."""
    target = plan.target
    config = target.configuration.analysis
    pricing = vision_price(config.provider, config.model, config.price_version)
    unknown, clean = await _history(store, plan)
    priced = (
        pricing is not None
        and config.vision_prompt_hash == vision_prompt_fingerprint(config.vision_prompt_version)
        and stored_identity(target.configuration) == planned_identity(config)
    )
    reservation = None
    if priced and unknown == 0 and pricing is not None:
        per_window = pricing.reservation_cny(pricing.context_limit_tokens, config.max_output_tokens)
        reservation = str(per_window * len(plan.missing))
    report: dict[str, object] = {
        "schemaVersion": "analysis-window-gaps-v1",
        "readOnly": True,
        "matchedWindows": len(plan.origins),
        "frameUses": sum(int(row["frames"]) for row in plan.missing),
        "windows": list(plan.missing),
        "unknownAttempts": unknown,
        "priceVersion": pricing.version if priced and pricing else None,
        "onePassReservationCny": reservation,
    }
    report["evidenceSha256"] = digest(
        [
            plan.snapshot_sha256,
            {stage: asdict(origin) for stage, origin in plan.origins.items()},
            report,
        ]
    )
    if (
        not clean
        or pricing is None
        or reservation is None
        or not plan.origins
        or not plan.missing
        or target.configuration.repair_source_run_id is not None
        or len(plan.missing) > config.max_requests
        or sum(int(row["frames"]) for row in plan.missing) > config.max_input_frames
    ):
        return report, None
    cap = min(Decimal(reservation), target.configuration.max_cost_cny)
    if cap < pricing.reservation_cny(pricing.context_limit_tokens, config.max_output_tokens):
        return report, None
    quote = digest(
        [
            "analysis-unsent-windows-v1",
            project.resolve().as_posix(),
            target.run_id,
            report["evidenceSha256"],
            plan.missing_hashes,
            str(cap),
        ]
    )
    return report, {"quoteSha256": quote, "maxCostCny": str(cap)}


async def check_reuse_quote(
    store: SqliteTimelineStore, project: Path, plan: ReusePlan, quote: str, confirmed: str | None
) -> None:
    if confirmed is None:
        if plan.quote_sha256 == quote:
            return
    elif plan.origins and plan.missing:
        _, offer = await missing_preview(store, project, plan)
        if offer == {"quoteSha256": quote, "maxCostCny": confirmed}:
            return
    raise _unavailable(plan.target.run_id, "可复用窗口或费用已变化，请重新核对。")


def saved_window_origin(
    timeline: StoredTimeline,
    stage: str,
    stage_events: tuple[str, ...],
    key: str,
) -> WindowReuse | None:
    source_checkpoint = next((row for row in timeline.checkpoints if row.stage_id == stage), None)
    attempts = [row for row in timeline.invocations if row.stage_id == stage]
    if (
        source_checkpoint is None
        or source_checkpoint.status != StageStatus.COMPLETED
        or source_checkpoint.output_hash != digest(stage_events)
        or len(attempts) != 1
    ):
        return None
    events = {event.event_id: event for event in timeline.events}
    return WindowReuse(
        timeline.run.run_id,
        stage,
        attempts[0].invocation_id,
        key,
        window_event_digest(tuple(events[event_id] for event_id in stage_events)),
        stage_events,
    )


async def _pick_origin(
    store: SqliteTimelineStore,
    target: StoredRun,
    window: tuple[EvidenceReference, ...],
    stage: str,
    cache: WindowSegmentCache | None,
    sources: dict[str, StoredTimeline],
    saved: dict[str, dict[str, tuple[str, ...]]],
) -> WindowReuse | None:
    key = reuse_window_key(target, window)
    if cache:
        with suppress(AppError, KeyError, OSError, ValueError):
            cached = cache.load_origin(key)
            if cached is not None:
                await verified_reused_events(store, target, window, cached, sources)
                return cached
    for source_id, stage_ids in saved.items():
        with suppress(AppError, KeyError, OSError, ValueError):
            origin = saved_window_origin(
                sources[source_id], stage, stage_ids.get(stage, ()), fingerprint(key)
            )
            if origin is not None:
                await verified_reused_events(store, target, window, origin, sources)
                return origin
    return None


async def reuse_plan(store: SqliteTimelineStore, project: Path, run_id: str) -> ReusePlan:
    (snapshot,) = (await store.load_task_page(limit=1, run_id=run_id)).tasks
    target = snapshot.run
    stages = {row.stage_id: row for row in snapshot.checkpoints}
    media = stages.get("media")
    if (
        target.run_id != run_id
        or target.status
        not in (RunStatus.PENDING, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.INTERRUPTED)
        or not supports_cross_run_reuse(target.configuration.analysis)
        or any(
            item.stage_id != "asr" or item.metadata.provider != "faster-whisper-local"
            for item in snapshot.invocations
        )
        or media is None
        or media.status != StageStatus.COMPLETED
    ):
        raise _unavailable(run_id, "本机复用需要已准备的录像，且目标运行没有视觉调用。")
    bundle = await store.load_media_bundle(run_id)
    windows = vision_windows(bundle, target.configuration.analysis)
    planned = {f"vision-{index:06d}" for index in range(len(windows))}
    if stages.keys() - planned - {"media", "asr", "vision"}:
        raise _unavailable(run_id, "原任务的窗口或接续策略与本机复用不一致。")
    cache = None
    with suppress(OSError, ValueError):
        cache = WindowSegmentCache(project, read_only=True)
    origins: dict[str, WindowReuse] = {}
    missing = []
    missing_hashes = {}
    sources: dict[str, StoredTimeline] = {}
    saved: dict[str, dict[str, tuple[str, ...]]] = {}
    for source_id in await store.candidate_window_origin_runs(target.asset.sha256, run_id):
        with suppress(AppError, OSError, ValueError):
            if stored_identity((await store.load_run(source_id)).configuration) == stored_identity(
                target.configuration
            ):
                sources[source_id] = await store.load_timeline(source_id, require_completed=False)
                # A vision checkpoint hashes the original sequence, not the
                # chronological presentation order (same-start IDs can sort backwards).
                saved[source_id] = await store.vision_stage_event_ids(
                    source_id, in_response_order=True
                )
    for index, window in enumerate(windows):
        stage = f"vision-{index:06d}"
        checkpoint = stages.get(stage)
        if checkpoint is not None and checkpoint.status == StageStatus.COMPLETED:
            origin = await store.load_window_reuse(run_id, stage)
            if origin is None:
                raise _unavailable(run_id, "已保存窗口缺少本机复用回执。")
            events = await verified_reused_events(store, target, window, origin, sources)
            if checkpoint.output_hash != digest([event.event_id for event in events]):
                raise _unavailable(run_id, "已保存窗口的复用回执不一致。")
        else:
            origin = await _pick_origin(store, target, window, stage, cache, sources, saved)
        if origin is not None:
            origins[stage] = origin
        else:
            missing.append(_gap(index + 1, target, window))
            missing_hashes[stage] = reusable_window_digest(window)
    return ReusePlan(
        target,
        resume_snapshot_sha256(snapshot),
        len(windows),
        origins,
        tuple(missing),
        missing_hashes,
    )


async def require_fresh_batch_item(
    store: SqliteTimelineStore, project: Path, snapshot: RunTaskSnapshot
) -> None:
    """Early refusal, not a replacement for the writer-locked resume checks."""
    if paid_calls(snapshot.invocations):
        return  # Existing paid continuation: ordinary per-task rules still apply.
    target = snapshot.run
    wanted = stored_identity(target.configuration)
    unavailable = AppError(
        "analysis.batch_history_unavailable",
        "无法核对同源窗口或历史费用，本条未发送。请先核对原任务。",
        ExitCode.INPUT,
        target.run_id,
    )
    try:
        # Legacy prompts without cross-run support still require a clean ledger.
        plan = (
            await reuse_plan(store, project, target.run_id)
            if supports_cross_run_reuse(target.configuration.analysis)
            else None
        )
        # The cache tolerates unreadable origins. Zero verified hits is NOT proof
        # of zero calls. Include stopped attempts with no committed window too.
        history = await store.same_source_invocations(target.asset.sha256)
    except (AppError, OSError, ValueError, ArithmeticError) as error:
        raise unavailable from error
    if plan is not None:
        if plan.snapshot_sha256 != resume_snapshot_sha256(snapshot) or not plan.total:
            raise unavailable
        if plan.origins:
            raise AppError(
                "analysis.batch_reuse_available",
                f"本机已有 {len(plan.origins)}/{plan.total} 个可复用窗口，本条未发送。请单独核对。",
                ExitCode.INPUT,
                target.run_id,
            )
    found = False
    for run, attempts in history:
        if run.run_id == target.run_id:
            if run != target or attempts != snapshot.invocations:
                raise unavailable
            found = True
        if stored_identity(run.configuration) != wanted:
            continue
        if run.error_code == "storage.integrity":
            raise unavailable
        if run.status == RunStatus.COMPLETED or any(
            attempt.stage_id != "asr" or attempt.metadata.provider != "faster-whisper-local"
            for attempt in attempts
        ):
            raise AppError(
                "analysis.batch_previous_analysis",
                "同源同配置已有完成结果或调用记录，可能已计费。本条未发送，请先核对原任务。",
                ExitCode.INPUT,
                target.run_id,
            )
    if not found:
        raise unavailable


class _OfflineVision:
    capabilities = ProviderCapabilities(
        image_sequence=True,
        structured_output=True,
        max_images=MAX_IMAGES_V3,
        max_image_width=MAX_IMAGE_WIDTH_V5,
    )

    async def analyze(self, request: VisionRequest, context: CancellationContext) -> Never:
        raise _unavailable(request.run_id, "本机复用没有可用窗口，未发送视觉请求。")


async def execute_reuse(
    prepared: PreparedAnalyze,
    repository: Path,
    quote_sha256: str,
    confirmed: str | None = None,
) -> AnalyzeOutcome:

    run_id = prepared.resume
    if run_id is None:
        raise ValueError("Missing prepared run")
    analysis_runtime.require_project_space(prepared.project)
    store = await SqliteTimelineStore.open(prepared.project)
    try:
        plan = await reuse_plan(store, prepared.project, run_id)
        await check_reuse_quote(store, prepared.project, plan, quote_sha256, confirmed)
        if plan.target.asset.source_path != prepared.video:
            raise _unavailable(run_id, "本机复用条件已变化，请重新核对。")
        asr = LocalAsrProvider(repository, analysis_runtime.pinned_asr_settings(repository))
        if confirmed is not None:
            config = plan.target.configuration.analysis
            ledger = BudgetLedger(
                Decimal(confirmed),
                len(plan.missing),
                sum(int(row["frames"]) for row in plan.missing),
            )
        ports = AnalysisPorts(
            FfmpegMediaProcessor(repository),
            asr,
            _OfflineVision()
            if confirmed is None
            else analysis_runtime.vision_for_run(
                store, ledger, config.price_version, max_attempts=1
            ),
            store,
            asr.describe_request,
            offline_origins=plan.origins,
            repair_windows=plan.missing_hashes if confirmed is not None else None,
            admit=(
                lambda run, asset: admit_workspace_analysis(
                    repository, prepared.project, run, asset
                )
            )
            if confirmed is not None
            else None,
        )
        return await resume_analysis(prepared, store, prepared.project, ports)
    finally:
        await store.close()
