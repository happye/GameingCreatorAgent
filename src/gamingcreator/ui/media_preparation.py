"""Local background media preparation, with live ownership separate from saved batch state."""

import asyncio
import json
import os
import re
import threading
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from math import isfinite
from pathlib import Path
from typing import cast
from uuid import uuid4

from gamingcreator.application.analysis import legacy_analysis, planned_identity
from gamingcreator.application.analysis_reuse import paid_calls, stored_identity
from gamingcreator.application.entitlements import EntitlementError
from gamingcreator.application.inputs import AnalysisConfig
from gamingcreator.application.media_batch import MediaBatchPlan
from gamingcreator.application.pricing import QWEN4_MAX
from gamingcreator.application.storage import StageStatus
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.deepseek_vision import (
    MODEL as DEEPSEEK_MODEL,
)
from gamingcreator.infrastructure.deepseek_vision import (
    PROMPT_VERSION_V7,
    vision_prompt_fingerprint,
)
from gamingcreator.infrastructure.entitlement_usage import (
    load_selection,
    preparation_key,
    probe_duration_seconds,
    record_preparation_if_new,
)
from gamingcreator.infrastructure.local_files import LocalInputReader
from gamingcreator.infrastructure.local_paths import is_link, resolve_existing
from gamingcreator.infrastructure.media_batch_files import MediaBatchFiles
from gamingcreator.infrastructure.media_preparation_runtime import (
    execute_prepare_media_batch,
    require_media_preparation_config,
    require_resumable_project,
)
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore, _hash
from gamingcreator.infrastructure.studio_materials import removed_imports, removed_sources

PROFILES = {
    "frames": "config.example.json",
    "temporal": "config.temporal.example.json",
    "detailed": "config.detailed-v6.example.json",
    QWEN4_MAX.model_version: "config.detailed-v6.example.json",
}
# Listed in Studio's preferred order. Historical profiles remain readable and resumable.
SELECTABLE_PROFILES = (
    (QWEN4_MAX.model_version, "阿里云百炼（北京）", QWEN4_MAX.model_version),
    ("detailed", "DeepSeek", DEEPSEEK_MODEL),
)
TERMINAL = {"finished", "partial", "failed", "cancelled"}


def _creations_root(repository: Path) -> Path:
    return repository.resolve() / ".cache" / "workspace" / "creations"


def _entitlement_selection(repository: Path) -> dict[str, object] | None:
    return load_selection(_creations_root(repository))


def _invalid(message: str = "请填写有效的项目、录像路径和准备参数。") -> AppError:
    return AppError("input.media_preparation", message, ExitCode.INPUT)


def _local_recording_reference(value: str) -> bool:
    # Browser requests may contain Windows paths on a POSIX host, where
    # Path.drive would be empty. Reject network and device namespaces before
    # resolution or metering. Ordinary drive letters/relative paths still work.
    windows = value.replace("/", "\\")
    return (
        "://" not in value
        and not windows.startswith("\\\\")
        and not (
            value.startswith("\\")
            and windows.casefold().startswith(("\\??\\", "\\device\\", "\\global??\\"))
        )
    )


def preparation_project(repository: Path, value: str) -> Path:
    if type(value) is not str or not value.strip() or len(value) > 8192 or "\0" in value:
        raise _invalid()
    requested = Path(value)
    try:
        # resolve_existing/is_link instead of Path.resolve(): the project folder may be
        # created and its database deleted concurrently by a running job (TD012).
        root = resolve_existing(repository)
        artifacts = resolve_existing(root / "artifacts")
        project = resolve_existing(requested if requested.is_absolute() else root / requested)
    except OSError:
        raise _invalid("准备项目须位于当前仓库的artifacts目录内。") from None
    if (
        not artifacts.is_relative_to(root)
        or project == artifacts
        or not project.is_relative_to(artifacts)
        or is_link(project / "timeline.sqlite3")
        or _hard_linked(project / "timeline.sqlite3")
    ):
        raise _invalid("准备项目须位于当前仓库的artifacts目录内。")
    return project


def _hard_linked(path: Path) -> bool:
    # A second name for the database could be an outside file that preparation would
    # then write into. Only >1 is evidence: a file mid-deletion reports 0 (TD012).
    try:
        return os.lstat(path).st_nlink > 1
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _timeout(value: object) -> float:
    if (
        type(value) not in (int, float)
        or not isfinite(cast(float, value))
        or not 1 <= cast(float, value) <= 86400
    ):
        raise _invalid("每段准备时间须为1–86400秒。")
    return float(cast(float, value))


def _clock() -> str:
    return datetime.now(UTC).isoformat()


def _batch_view(plan: MediaBatchPlan, state: dict[str, object]) -> dict[str, object]:
    rows = cast(list[dict[str, object]], state["items"])
    return {
        "batchId": plan.batch_id,
        "status": state["status"],
        "exitCode": state["exitCode"],
        "maxCostCnyPerTask": str(plan.max_cost_cny),
        "timeoutSeconds": plan.timeout_seconds,
        "items": [
            {**row, "sourceName": item.video.name}
            for item, row in zip(plan.items, rows, strict=True)
        ],
        "modelInvocations": 0,
        "newReservations": 0,
    }


@dataclass
class _Job:
    identifier: str
    project: Path
    arguments: dict[str, object]
    names: dict[str, str]
    thread: threading.Thread | None = None
    loop: asyncio.AbstractEventLoop | None = None
    task: asyncio.Task[dict[str, object]] | None = None
    status: str = "queued"
    cancel_requested: bool = False
    progress: dict[str, object] | None = None
    result: dict[str, object] | None = None
    error: dict[str, object] | None = None
    started_at: str = field(default_factory=_clock)
    updated_at: str = field(default_factory=_clock)


async def _model_sources(
    project: Path, ids: list[str], config: AnalysisConfig
) -> tuple[dict[str, str], list[str], Decimal]:
    """Resolve local originals on the server. A profile change never edits a saved run."""
    hidden = {run for _, run in removed_imports(project)}
    removed = removed_sources(project)
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        paths = {}
        cap = Decimal("5")
        for rid in ids:
            run = await store.load_run(rid)
            sha = run.asset.sha256
            if rid in hidden or sha in removed or _hash(run.asset.source_path) != sha:
                raise _invalid("录像已移除或内容有变化，请重新打开素材。")
            paths[sha] = str(run.asset.source_path)
            cap = min(cap, run.configuration.max_cost_cny)
        matched = {}
        current = planned_identity(config)
        legacy = legacy_analysis(config)
        previous = planned_identity(legacy) if legacy else None
        for rid, _status in sorted(await store.list_runs(), key=lambda r: r[1] != "completed"):
            if rid in hidden:
                continue
            run = await store.load_run(rid)
            sha = run.asset.sha256
            if sha not in paths or sha in matched:
                continue
            identity = stored_identity(run.configuration)
            if identity != current and not (
                identity == previous
                and (_status == "completed" or paid_calls(await store.load_invocations(rid)))
            ):
                continue
            if any(
                cp.stage_id == "media" and cp.status == StageStatus.COMPLETED
                for cp in await store.load_checkpoints(rid)
            ):
                matched[sha] = rid
        return matched, [p for sha, p in paths.items() if sha not in matched], cap
    finally:
        await store.close()


class MediaPreparationJobs:
    def __init__(self, repository: Path) -> None:
        self.repository = repository.resolve()
        self._lock = threading.RLock()
        self._jobs: dict[str, _Job] = {}
        self._closed = False

    def _profile_config(self, profile: str) -> tuple[bytes, AnalysisConfig]:
        directory = self.repository
        if (directory / ".gamingcreator-app.json").is_file():
            directory /= "docs/references/media-preparation"
        path = directory / PROFILES[profile]
        config = require_media_preparation_config(LocalInputReader().load_config(path))
        content = path.read_bytes()
        if profile in ("detailed", QWEN4_MAX.model_version):
            config = replace(
                config,
                vision_prompt_version=PROMPT_VERSION_V7,
                vision_prompt_hash=vision_prompt_fingerprint(PROMPT_VERSION_V7),
            )
            if profile == QWEN4_MAX.model_version:
                config = replace(
                    config, provider="bailian", model=profile, price_version=QWEN4_MAX.version
                )
            settings = json.loads(content)
            settings["vision"].update(
                provider=config.provider,
                model=config.model,
                priceVersion=config.price_version,
                promptVersion=config.vision_prompt_version,
                promptHash=config.vision_prompt_hash,
            )
            content = json.dumps(settings, ensure_ascii=False).encode()
        return content, config

    def select_model(self, document: dict[str, object]) -> dict[str, object]:
        if type(document) is not dict or set(document) != {"project", "profile", "runIds"}:
            raise _invalid()
        ref, profile, ids = document["project"], document["profile"], document["runIds"]
        if (
            not isinstance(ref, str)
            or not isinstance(profile, str)
            or profile not in {p[0] for p in SELECTABLE_PROFILES}
            or not isinstance(ids, list)
            or not 1 <= len(ids) <= 20
            or not all(
                isinstance(r, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", r)
                for r in ids
            )
        ):
            raise _invalid("请选择录像和可用的分析模型。")
        project = preparation_project(self.repository, ref)
        try:
            _, config = self._profile_config(profile)
            existing, paths, cap = asyncio.run(_model_sources(project, ids, config))
        except OSError:
            raise _invalid("找不到原片或模型设置，请检查文件。") from None
        job = (
            self.submit(
                dict(
                    project=ref,
                    paths=paths,
                    profile=profile,
                    maxCostCny=str(cap),
                    timeoutSeconds=3600,
                )
            )
            if paths
            else None
        )
        return {"project": ref, "model": config.model, "existing": existing, "job": job}

    def submit(self, document: dict[str, object]) -> dict[str, object]:
        if type(document) is not dict:
            raise _invalid()
        resume = "resume" in document
        fields = (
            {"project", "resume", "timeoutSeconds"}
            if resume
            else {"project", "paths", "profile", "maxCostCny", "timeoutSeconds"}
        )
        if set(document) != fields or type(document["project"]) is not str:
            raise _invalid()
        project = preparation_project(self.repository, document["project"])
        timeout = _timeout(document["timeoutSeconds"])
        identifier = uuid4().hex
        arguments: dict[str, object] = {"timeout_seconds": timeout}
        input_bytes: bytes | None = None
        config_bytes: bytes | None = None
        names: dict[str, str]
        pending_meter = None
        if resume:
            batch_id = document["resume"]
            if type(batch_id) is not str or not re.fullmatch(r"[a-f0-9]{32}", batch_id):
                raise _invalid("批次号无效。")
            try:
                # Same rule as the CLI: without the database, only a batch that provably
                # never started may resume (TD013); resubmitting would orphan it.
                require_resumable_project(project, MediaBatchFiles(project, batch_id))
            except (ValueError, AppError):
                raise _invalid(
                    "原项目数据库缺失且项目里已有其他记录，不能安全续跑；请保留项目资料并检查。"
                ) from None
            try:
                plan, _, _ = MediaBatchFiles(project, batch_id).load()
                require_media_preparation_config(plan.config)
            except (OSError, ValueError, AppError):
                raise _invalid("原批次资料无法核对，请保留文件并检查后再继续。") from None
            arguments["resume"] = batch_id
            names = {item.item_id: item.video.name for item in plan.items}
        else:
            profile = document["profile"]
            paths = document["paths"]
            budget = document["maxCostCny"]
            if type(profile) is not str or profile not in PROFILES:
                raise _invalid("所选画面解析模型不受此版本支持。请刷新列表并重新选择。")
            if (
                type(paths) is not list
                or not 1 <= len(paths) <= 100
                or type(budget) is not str
                or len(budget) > 64
            ):
                raise _invalid()
            try:
                amount = Decimal(budget)
                if not amount.is_finite() or amount <= 0:
                    raise ValueError
                config_bytes, _ = self._profile_config(profile)
            except (InvalidOperation, ValueError, OSError, AppError):
                raise _invalid("准备方案或以后每段分析上限无效。") from None
            items = []
            for index, value in enumerate(paths):
                if (
                    type(value) is not str
                    or not value.strip()
                    or len(value) > 16384
                    or "\0" in value
                ):
                    raise _invalid("每段录像须填写本地路径。")
                if not _local_recording_reference(value):
                    raise _invalid("请使用本机录像路径。")
                path = Path(value)
                path = (path if path.is_absolute() else self.repository / path).resolve()
                items.append({"id": f"录像{index + 1}", "path": str(path)})
            if len({row["path"].casefold() for row in items}) != len(items):
                raise _invalid("同一录像路径请只提交一次。")
            names = {row["id"]: Path(row["path"]).name for row in items}
            input_bytes = json.dumps(
                {"schemaVersion": "media-batch-input-v1", "items": items}, ensure_ascii=False
            ).encode()
            arguments["max_cost_cny"] = budget
            videos = [Path(row["path"]) for row in items]
            pending_meter = (
                preparation_key(project, videos),
                sum(probe_duration_seconds(self.repository, video) for video in videos),
            )
        with self._lock:
            if self._closed or any(
                job.thread is not None and job.thread.is_alive() for job in self._jobs.values()
            ):
                raise AppError(
                    "storage.preparation_busy",
                    "已有批次正在准备，请完成或停止后再提交。",
                    ExitCode.STORAGE,
                )
            if pending_meter is not None:
                key, seconds = pending_meter
                try:
                    record_preparation_if_new(
                        _creations_root(self.repository),
                        key=key,
                        seconds=seconds,
                        now=_clock(),
                        selection=_entitlement_selection(self.repository),
                    )
                except EntitlementError as error:
                    raise AppError("entitlement.denied", str(error), ExitCode.INPUT) from error
            if len(self._jobs) >= 100:
                oldest = next(iter(self._jobs))
                del self._jobs[oldest]
            if input_bytes is not None and config_bytes is not None:
                directory = self.repository / ".cache" / "ui-media-preparation" / identifier
                directory.mkdir(parents=True)
                for filename, content in (
                    ("input.json", input_bytes),
                    ("config.json", config_bytes),
                ):
                    with (directory / filename).open("xb") as stream:
                        stream.write(content)
                arguments.update(
                    input_path=directory / "input.json", config_path=directory / "config.json"
                )
            job = _Job(identifier, project, arguments, names)
            self._jobs[identifier] = job
            job.thread = threading.Thread(
                target=self._run, args=(job,), name=f"media-preparation-{identifier}", daemon=True
            )
            job.thread.start()
            return self._view(job, document["project"])

    def _view(self, job: _Job, project_reference: str) -> dict[str, object]:
        return deepcopy(
            {
                "schemaVersion": "media-preparation-job-v1",
                "jobId": job.identifier,
                "project": project_reference,
                "batchId": job.progress["batchId"] if job.progress else job.arguments.get("resume"),
                "status": job.status,
                "live": job.thread is not None and job.thread.is_alive(),
                "cancellationRequested": job.cancel_requested,
                "registeringNames": list(job.names.values()) if job.progress is None else [],
                "progress": job.progress,
                "result": job.result,
                "error": job.error,
                "startedAt": job.started_at,
                "updatedAt": job.updated_at,
                "modelInvocations": 0,
                "newReservations": 0,
            }
        )

    def _owned(self, project: Path, identifier: str) -> _Job:
        job = self._jobs.get(identifier)
        if job is None or job.project != project:
            raise AppError("input.preparation_job", "本项目没有这个页面准备任务。", ExitCode.INPUT)
        return job

    def get(self, project_reference: str, identifier: str) -> dict[str, object]:
        project = preparation_project(self.repository, project_reference)
        with self._lock:
            return self._view(self._owned(project, identifier), project_reference)

    def cancel(self, project_reference: str, identifier: str) -> dict[str, object]:
        project = preparation_project(self.repository, project_reference)
        with self._lock:
            job = self._owned(project, identifier)
            if job.status not in TERMINAL:
                job.cancel_requested = True
                job.status = "cancelling"
                if (
                    job.loop is not None
                    and job.task is not None
                    and not job.loop.is_closed()
                    and not job.task.done()
                ):
                    job.loop.call_soon_threadsafe(job.task.cancel)
            return self._view(job, project_reference)

    def _run(self, job: _Job) -> None:
        def progress(document: dict[str, object]) -> None:
            with self._lock:
                snapshot = deepcopy(document)
                for row in cast(list[dict[str, object]], snapshot["items"]):
                    row["sourceName"] = job.names[cast(str, row["id"])]
                job.progress = snapshot
                job.updated_at = _clock()

        async def execute() -> dict[str, object]:
            with self._lock:
                job.loop = asyncio.get_running_loop()
                job.task = asyncio.create_task(
                    execute_prepare_media_batch(
                        job.project,
                        self.repository,
                        on_progress=progress,
                        input_path=cast(Path | None, job.arguments.get("input_path")),
                        config_path=cast(Path | None, job.arguments.get("config_path")),
                        max_cost_cny=cast(str | None, job.arguments.get("max_cost_cny")),
                        resume=cast(str | None, job.arguments.get("resume")),
                        timeout_seconds=cast(float, job.arguments["timeout_seconds"]),
                    )
                )
                if job.cancel_requested:
                    job.task.cancel()
                else:
                    job.status = "running"
            return await job.task

        try:
            result = asyncio.run(execute())
            with self._lock:
                job.result = result
                state = str(result["status"])
                job.status = state if state in TERMINAL else "failed"
        except asyncio.CancelledError:
            with self._lock:
                job.status = "cancelled"
        except Exception as error:
            with self._lock:
                job.status = "failed"
                job.error = (
                    {"code": error.code, "message": error.message}
                    if isinstance(error, AppError)
                    else {
                        "code": "environment.media_preparation",
                        "message": "本地准备停止，请检查环境后明确续跑。",
                    }
                )
        finally:
            with self._lock:
                job.loop = None
                job.task = None
                job.updated_at = _clock()

    def active(self, project: Path, project_reference: str) -> dict[str, object] | None:
        with self._lock:
            return next(
                (
                    self._view(job, project_reference)
                    for job in self._jobs.values()
                    if job.project == project and job.thread is not None and job.thread.is_alive()
                ),
                None,
            )

    def catalog(
        self, project_reference: str, *, limit: int = 20, offset: int = 0
    ) -> dict[str, object]:
        project = preparation_project(self.repository, project_reference)
        if (
            type(limit) is not int
            or not 1 <= limit <= 100
            or type(offset) is not int
            or not 0 <= offset <= 1_000_000
        ):
            raise _invalid()
        directories = sorted(
            (
                path
                for path in (project / "media-batches").glob("*")
                if re.fullmatch(r"[a-f0-9]{32}", path.name) and path.is_dir()
            ),
            key=lambda path: path.name,
        )
        batches = []
        for directory in directories[offset : offset + limit]:
            if not re.fullmatch(r"[a-f0-9]{32}", directory.name):
                continue
            try:
                plan, state, _ = MediaBatchFiles(project, directory.name).load()
                batches.append({**_batch_view(plan, state), "readable": True})
            except (OSError, ValueError, AppError):
                batches.append(
                    {
                        "batchId": directory.name,
                        "readable": False,
                        "message": "批次资料无法核对，请保留文件后检查。",
                    }
                )
        return {
            "schemaVersion": "media-preparation-catalog-v1",
            "projectExists": (project / "timeline.sqlite3").is_file(),
            "project": project_reference,
            "batches": batches,
            "analysisProfiles": [
                {"id": key, "providerLabel": label, "model": model}
                for key, label, model in SELECTABLE_PROFILES
            ],
            "total": len(directories),
            "offset": offset,
            "limit": limit,
            "activeJob": self.active(project, project_reference),
            "modelInvocations": 0,
            "newReservations": 0,
        }

    def close(self) -> None:
        with self._lock:
            self._closed = True
            jobs = list(self._jobs.values())
        for job in jobs:
            self.cancel(str(job.project), job.identifier)
        for job in jobs:
            if job.thread is not None:
                job.thread.join(timeout=5)
