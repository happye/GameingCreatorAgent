"""Studio's explicit local-only analysis from verified visual windows."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Never

from gamingcreator.application.analysis import (
    AnalysisPorts,
    AnalyzeOutcome,
    resume_analysis,
    vision_windows,
)
from gamingcreator.application.analysis_recovery import resume_snapshot_sha256
from gamingcreator.application.analysis_reliability import (
    verified_reused_events,
    window_event_digest,
)
from gamingcreator.application.analysis_reuse import stored_identity
from gamingcreator.application.inputs import PreparedAnalyze
from gamingcreator.application.providers import (
    CancellationContext,
    ProviderCapabilities,
    VisionRequest,
)
from gamingcreator.application.storage import (
    RunStatus,
    StageStatus,
    StoredRun,
    StoredTimeline,
    WindowReuse,
)
from gamingcreator.application.window_segments import (
    digest,
    fingerprint,
    reuse_window_key,
    supports_cross_run_reuse,
)
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.models import EvidenceReference
from gamingcreator.infrastructure import analysis_runtime
from gamingcreator.infrastructure.deepseek_vision import MAX_IMAGE_WIDTH_V5, MAX_IMAGES_V3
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
    return ReusePlan(target, resume_snapshot_sha256(snapshot), len(windows), origins)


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
) -> AnalyzeOutcome:

    run_id = prepared.resume
    if run_id is None:
        raise ValueError("Missing prepared run")
    analysis_runtime.require_project_space(prepared.project)
    store = await SqliteTimelineStore.open(prepared.project)
    try:
        plan = await reuse_plan(store, prepared.project, run_id)
        if plan.quote_sha256 != quote_sha256 or plan.target.asset.source_path != prepared.video:
            raise _unavailable(run_id, "本机复用条件已变化，请重新核对。")
        asr = LocalAsrProvider(repository, analysis_runtime.pinned_asr_settings(repository))
        ports = AnalysisPorts(
            FfmpegMediaProcessor(repository),
            asr,
            _OfflineVision(),
            store,
            asr.describe_request,
            offline_origins=plan.origins,
        )
        return await resume_analysis(prepared, store, prepared.project, ports)
    finally:
        await store.close()
