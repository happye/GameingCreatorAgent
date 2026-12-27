"""Shared local runtime for CLI and Studio analysis."""

import shutil
from pathlib import Path
from uuid import uuid4

from gamingcreator.application.analysis import (
    AnalysisPorts,
    AnalyzeOutcome,
    planned_identity,
    resume_analysis,
    run_new_analysis,
)
from gamingcreator.application.analysis_recovery import (
    isolated_resume_quote,
    resume_snapshot_sha256,
)
from gamingcreator.application.analysis_reliability import POLICY
from gamingcreator.application.analysis_reuse import (
    find_matches,
    paid_calls,
    refuse_duplicate_analysis,
    refuse_resuming_duplicate,
    stored_identity,
)
from gamingcreator.application.asr import LocalAsrSettings
from gamingcreator.application.budget import BudgetLedger, InvocationRecorder
from gamingcreator.application.inputs import AnalysisConfig, PreparedAnalyze
from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004, QWEN4_MAX, supported_vision
from gamingcreator.application.providers import CancellationContext
from gamingcreator.application.storage import RunStatus
from gamingcreator.domain.errors import AppError, ExitCode, invalid_config
from gamingcreator.infrastructure.asr_models import load_pinned_asr_settings
from gamingcreator.infrastructure.deepseek_vision import (
    DeepSeekVisionProvider,
    vision_prompt_fingerprint,
)
from gamingcreator.infrastructure.entitlement_usage import admit_workspace_analysis
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.http_transport import HttpxVisionTransport
from gamingcreator.infrastructure.local_asr import LocalAsrProvider
from gamingcreator.infrastructure.project_reuse import find_completed
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.window_segment_cache import WindowSegmentCache


def require_project_space(project: Path) -> None:
    anchor = project
    while not anchor.exists():
        parent = anchor.parent
        if parent == anchor:
            break
        anchor = parent
    try:
        free = shutil.disk_usage(anchor).free
    except OSError:
        raise AppError(
            "environment.disk", "无法检查项目所在磁盘的可用空间。", ExitCode.ENVIRONMENT
        ) from None
    if free <= 0:
        raise AppError("environment.disk", "项目所在磁盘没有可用空间。", ExitCode.ENVIRONMENT)


def pinned_asr_settings(repository: Path) -> LocalAsrSettings:
    try:
        return load_pinned_asr_settings(repository)
    except (OSError, ValueError, KeyError, TypeError):
        raise AppError(
            "environment.asr", "本地 ASR 模型清单不可用。", ExitCode.ENVIRONMENT
        ) from None


def vision_for_run(
    recorder: InvocationRecorder,
    budget: BudgetLedger,
    price_version: str | None = None,
    *,
    max_attempts: int = 3,
) -> DeepSeekVisionProvider:
    if price_version == QWEN4_MAX.version:
        from gamingcreator.infrastructure.qwen_vision import QwenVisionTransport

        return DeepSeekVisionProvider(
            QwenVisionTransport(), budget, None, recorder, price_snapshot=QWEN4_MAX, max_attempts=1
        )
    if price_version is not None and price_version != DEEPSEEK_FLASH_20261004.version:
        raise invalid_config()
    return DeepSeekVisionProvider(
        HttpxVisionTransport(),
        budget,
        None,
        recorder,
        price_snapshot=DEEPSEEK_FLASH_20261004 if price_version else None,
        max_attempts=max_attempts,
    )


def require_analysis_config(config: AnalysisConfig) -> None:
    """A new run's configuration must name the supported model and its pinned prompt."""
    if not supported_vision(config.provider, config.model, config.price_version) or (
        config.provider == "bailian"
        and config.vision_prompt_version not in ("phase0-vision-v6", "phase0-vision-v7")
    ):
        raise invalid_config()
    if config.vision_prompt_hash is not None and config.vision_prompt_hash != (
        vision_prompt_fingerprint(config.vision_prompt_version)
    ):
        raise invalid_config()


async def execute_analyze(
    prepared: PreparedAnalyze,
    repository: Path,
    *,
    allow_reanalysis: bool = False,
    recovery_quote_sha256: str | None = None,
) -> AnalyzeOutcome:
    project = prepared.project.resolve()
    if recovery_quote_sha256 is not None and (
        prepared.resume is None
        or prepared.window_failure_policy != POLICY
        or prepared.retry_uncertain
        or prepared.config is not None
        or prepared.max_cost_cny is not None
        or allow_reanalysis
    ):
        raise AppError(
            "analysis.recovery_quote_stale",
            "续跑确认与保存的运行不一致。",
            ExitCode.INPUT,
            prepared.resume,
        )
    require_project_space(project)
    if prepared.resume is not None:
        return await _resume(
            prepared, project, repository, prepared.resume, allow_reanalysis, recovery_quote_sha256
        )
    config, budget = prepared.config, prepared.max_cost_cny
    if config is None or budget is None:
        raise invalid_config()
    require_analysis_config(config)
    asset = await FfmpegMediaProcessor(repository).probe(
        prepared.video, CancellationContext("probe", 120)
    )
    store = await SqliteTimelineStore.open(project)
    try:
        if not allow_reanalysis:
            # Before any provider or budget ledger exists: never pay twice for one output.
            refuse_duplicate_analysis(
                await find_matches(store, asset.sha256, planned_identity(config)), prepared.video
            )
        asr_settings = pinned_asr_settings(repository)
        ledger = BudgetLedger(budget, config.max_requests, config.max_input_frames)
        asr_provider = LocalAsrProvider(repository, asr_settings)
        ports = AnalysisPorts(
            FfmpegMediaProcessor(repository),
            asr_provider,
            vision_for_run(store, ledger, config.price_version),
            store,
            asr_provider.describe_request,
            _segment_cache(project),
            admit=lambda run_id, asset: admit_workspace_analysis(
                repository, project, run_id, asset
            ),
        )
        return await run_new_analysis(prepared, ports, asset, project, run_id=uuid4().hex)
    finally:
        await store.close()


async def _resume(
    prepared: PreparedAnalyze,
    project: Path,
    repository: Path,
    run_id: str,
    allow_reanalysis: bool,
    recovery_quote_sha256: str | None,
) -> AnalyzeOutcome:
    if not (project / "timeline.sqlite3").is_file():
        raise AppError("input.resume", "找不到可续跑的项目。", ExitCode.INPUT)
    store = await SqliteTimelineStore.open(project)
    try:
        if recovery_quote_sha256 is not None:
            await _require_isolated_resume_quote(store, project, run_id, recovery_quote_sha256)
        if prepared.studio_snapshot_sha256 is not None:
            (snapshot,) = (await store.load_task_page(limit=1, run_id=run_id)).tasks
            if resume_snapshot_sha256(snapshot) != prepared.studio_snapshot_sha256:
                raise AppError(
                    "analysis.start_snapshot_stale",
                    "运行或费用状态已变化，请刷新分析状态并重新确认。",
                    ExitCode.INPUT,
                    run_id,
                )
        try:
            stored = await store.load_run(run_id)
        except AppError as error:
            raise AppError(error.code, error.message, error.exit_code, run_id) from error
        ports = None
        if stored.status != RunStatus.COMPLETED:
            if stored.asset.source_path.resolve() != prepared.video.resolve():
                raise AppError("input.resume", "续跑视频与原运行不一致。", ExitCode.INPUT, run_id)
            stored_config = stored.configuration.analysis
            if (
                stored_config.vision_prompt_hash is not None
                and stored_config.vision_prompt_hash
                != vision_prompt_fingerprint(stored_config.vision_prompt_version)
            ):
                raise invalid_config()
            require_analysis_config(stored_config)
            if not allow_reanalysis and not paid_calls(await store.load_invocations(run_id)):
                root = repository.resolve() / "artifacts"
                if project.is_relative_to(root) and await find_completed(
                    project, stored.asset.sha256, stored_config, root=root
                ):
                    raise AppError(
                        "analysis.already_available",
                        "其他项目已分析这段录像。重新打开项目即可使用，未发送画面。",
                        ExitCode.INPUT,
                        run_id,
                    )
                # A freely prepared run has paid for nothing yet; continuing it must not
                # repeat a result another run with the same settings already paid for.
                refuse_resuming_duplicate(
                    await find_matches(
                        store,
                        stored.asset.sha256,
                        stored_identity(stored.configuration),
                        exclude=run_id,
                    ),
                    run_id,
                )
            ledger = BudgetLedger(
                stored.configuration.max_cost_cny,
                stored_config.max_requests,
                stored_config.max_input_frames,
            )
            if stored_config.schema_version == 2:
                ledger.restore(await store.load_invocations(run_id))
            asr_provider = LocalAsrProvider(repository, pinned_asr_settings(repository))
            ports = AnalysisPorts(
                FfmpegMediaProcessor(repository),
                asr_provider,
                (
                    vision_for_run(store, ledger, stored_config.price_version, max_attempts=1)
                    if recovery_quote_sha256 is not None
                    else vision_for_run(store, ledger, stored_config.price_version)
                ),
                store,
                asr_provider.describe_request,
                None if recovery_quote_sha256 is not None else _segment_cache(project),
                admit=lambda run_id, asset: admit_workspace_analysis(
                    repository, project, run_id, asset
                ),
            )
        return await resume_analysis(prepared, store, project, ports)
    finally:
        await store.close()


async def _require_isolated_resume_quote(
    store: SqliteTimelineStore, project: Path, run_id: str, expected_sha256: str
) -> None:
    stale = AppError(
        "analysis.recovery_quote_stale",
        "运行、费用或窗口状态已变化，请重新核对续跑费用。",
        ExitCode.INPUT,
        run_id,
    )
    try:
        quote = await isolated_resume_quote(store, project, run_id)
    except AppError as error:
        raise stale from error
    if quote["quoteSha256"] != expected_sha256:
        raise stale


def _segment_cache(project: Path) -> WindowSegmentCache | None:
    """Window reuse is an optimisation: an unusable cache root only disables it."""
    try:
        return WindowSegmentCache(project)
    except (OSError, ValueError):
        return None
