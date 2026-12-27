"""Shared local batch preparation for CLI and Studio, with no model sends."""

from collections.abc import Callable
from decimal import Decimal
from math import isfinite
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from gamingcreator.application.inputs import AnalysisConfig
from gamingcreator.application.media_batch import (
    MediaBatchItem,
    MediaBatchPlan,
    loads_batch_input,
    run_media_batch,
)
from gamingcreator.application.pricing import vision_price
from gamingcreator.domain.errors import AppError, ExitCode, invalid_config
from gamingcreator.infrastructure.analysis_runtime import require_project_space
from gamingcreator.infrastructure.deepseek_vision import vision_prompt_fingerprint
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.local_files import LocalInputReader
from gamingcreator.infrastructure.local_paths import resolve_existing
from gamingcreator.infrastructure.media_batch_files import MediaBatchFiles, read_batch_bytes
from gamingcreator.infrastructure.project_reuse import reuse_input, reuse_prepared
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.studio_materials import (
    removed_imports,
    set_import_removed,
    set_source_removed,
)

_UNSTARTED_BATCH_FILES = frozenset(
    {
        "source-input.json",
        "analysis-config.json",
        "plan.json",
        "receipt.json",
        ".analysis-writer.lock",
    }
)


def require_resumable_project(project: Path, files: MediaBatchFiles) -> None:
    """Resume needs the project database, unless the batch provably never started (TD013).

    A hard stop between freezing a new batch and creating timeline.sqlite3 leaves only the
    frozen plan. Resuming is safe then and only then: the project holds nothing but this
    batch's frozen files (no runs, database, journal or batch state). A lost database with
    any other trace keeps the refusal, so lost analyses or unknown costs are never rebuilt.
    """
    if (project / "timeline.sqlite3").is_file():
        return
    try:
        top = {entry.name for entry in project.iterdir()}
        batches = {entry.name for entry in (project / "media-batches").iterdir()}
        own = {entry.name for entry in files.directory.iterdir()}
    except OSError:
        top = batches = own = set()
    only_frozen_batch = (
        top <= {"media-batches", ".analysis-writer.lock"}
        and batches == {files.batch_id}
        and "receipt.json" in own
        and own <= _UNSTARTED_BATCH_FILES
    )
    if not only_frozen_batch and not (project / "timeline.sqlite3").is_file():
        raise AppError("input.project", "找不到已分析的项目数据库。", ExitCode.INPUT)


def require_media_preparation_config(config: AnalysisConfig | None) -> AnalysisConfig:
    if (
        config is None
        or config.schema_version != 2
        or (
            config.provider == "bailian"
            and config.vision_prompt_version not in ("phase0-vision-v6", "phase0-vision-v7")
        )
        or vision_price(config.provider, config.model, config.price_version) is None
        or (
            config.vision_prompt_hash is not None
            and config.vision_prompt_hash != vision_prompt_fingerprint(config.vision_prompt_version)
        )
    ):
        raise invalid_config()
    return config


async def _freeze_batch(
    project: Path,
    repository: Path,
    input_path: Path,
    config_path: Path,
    max_cost_cny: str,
    timeout_seconds: float | None,
) -> MediaBatchFiles:
    input_path = input_path.resolve()
    source_bytes = read_batch_bytes(input_path)
    config_bytes = read_batch_bytes(config_path)
    config = require_media_preparation_config(LocalInputReader().load_config(config_path))
    budget = Decimal(max_cost_cny)
    if not budget.is_finite() or budget <= 0:
        raise ValueError("每任务后续上限须为有限正数。")
    inputs = loads_batch_input(source_bytes)
    existing: dict[Path, str] = {}
    root = repository.resolve() / "artifacts"
    if project.is_relative_to(root) and project != root:
        source_bytes = await reuse_input(
            project, source_bytes, config, root=root, existing=existing, cap=budget
        )
        inputs = loads_batch_input(source_bytes)
    items = tuple(
        MediaBatchItem(
            identifier,
            (Path(path) if Path(path).is_absolute() else input_path.parent / path).resolve(),
            existing.get(Path(path), uuid4().hex),
        )
        for identifier, path in inputs
    )
    if len({item.video for item in items}) != len(items):
        raise ValueError("清单不能重复同一本地路径。")
    require_project_space(project)
    plan = MediaBatchPlan(uuid4().hex, project, config, budget, timeout_seconds or 3600, items)
    files = MediaBatchFiles(project, plan.batch_id)
    files.create(plan, input_path.parent, source_bytes, config_bytes)
    return files


async def _finish_imports(
    store: SqliteTimelineStore, root: Path, result: dict[str, object], *, new_batch: bool
) -> None:
    project = store.project
    for row in cast(list[dict[str, Any]], result["items"]):
        if row["status"] == "prepared" and await reuse_prepared(store, row["runId"], root=root):
            saved = await store.load_run(row["runId"])
            row.update(
                status="analysis_started",
                message="已从本机复制分析结果，无需重新发送。",
                result={
                    "runId": saved.run_id,
                    "runStatus": str(saved.status),
                    "mediaId": saved.asset.media_id,
                    "nextCommand": None,
                },
            )
        if new_batch and row["status"] in (
            "prepared",
            "analysis_started",
            "coverage_blocked",
        ):
            if row["status"] == "analysis_started" and row["result"]["runStatus"] == "completed":
                row["message"] = "已使用本机的分析结果，可以直接剪。"
            set_source_removed(project, row["sourceSha256"], False)
            for batch_id, hidden_run in removed_imports(project):
                if hidden_run == row["runId"]:
                    set_import_removed(project, batch_id, hidden_run, False)


async def execute_prepare_media_batch(
    project: Path,
    repository: Path,
    *,
    input_path: Path | None = None,
    config_path: Path | None = None,
    max_cost_cny: str | None = None,
    resume: str | None = None,
    timeout_seconds: float | None = None,
    on_progress: Callable[[dict[str, object]], None] | None = None,
) -> dict[str, object]:
    if timeout_seconds is not None and (not isfinite(timeout_seconds) or timeout_seconds <= 0):
        raise AppError("input.media_batch", "每素材期限须为有限正数。", ExitCode.INPUT)
    # Not Path.resolve(): a folder created concurrently can keep a \\?\ prefix there, and
    # the frozen plan would then never match this project on resume (TD012).
    try:
        project = resolve_existing(project)
    except OSError:
        raise AppError("input.media_batch", "素材批次项目路径无法解析。", ExitCode.INPUT) from None
    files = None
    try:
        if resume is not None:
            if input_path is not None or config_path is not None or max_cost_cny is not None:
                raise ValueError("续批次不能覆盖清单／配置／限额。")
            files = MediaBatchFiles(project, resume)
            require_resumable_project(project, files)
        else:
            if input_path is None or config_path is None or max_cost_cny is None:
                raise ValueError("新批次需要清单／配置／每任务后续上限。")
            files = await _freeze_batch(
                project, repository, input_path, config_path, max_cost_cny, timeout_seconds
            )
        files.acquire()
        if resume is not None:
            # Re-check under the batch lock: nothing may have started in between.
            require_resumable_project(project, files)
        plan, state, digest = files.load()
        require_media_preparation_config(plan.config)
        require_project_space(project)
        media = FfmpegMediaProcessor(repository)
        store = await SqliteTimelineStore.open(project)
        try:

            def checkpoint(document: dict[str, object]) -> None:
                files.save(document, plan, digest)
                if on_progress is not None:
                    on_progress(document)

            result = await run_media_batch(
                plan, state, media, store, checkpoint, timeout_seconds=timeout_seconds
            )
            root = repository.resolve() / "artifacts"
            if project.is_relative_to(root) and project != root:
                await _finish_imports(store, root, result, new_batch=resume is None)
                state.update(
                    items=result["items"], status=result["status"], exitCode=result["exitCode"]
                )
                checkpoint(state)
            return result
        finally:
            await store.close()
    except (OSError, ValueError, UnicodeError, KeyError, TypeError, ArithmeticError):
        raise AppError(
            "input.media_batch",
            "批次清单／配置／状态不符，请保留原资料并检查对应批次。",
            ExitCode.INPUT,
        ) from None
    finally:
        if files is not None:
            files.close()
