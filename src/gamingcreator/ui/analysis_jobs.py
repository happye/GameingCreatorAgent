"""Explicit in-UI resume of a saved analysis. Reads never start a model call."""

from __future__ import annotations

import asyncio
import threading
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from gamingcreator.application.analysis import AnalyzeOutcome
from gamingcreator.application.analysis_reuse import blocker_text
from gamingcreator.application.inputs import PreparedAnalyze
from gamingcreator.application.tasks import tasks_payload
from gamingcreator.cli.main import execute_analyze
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

SCHEMA_VERSION = "analysis-job-v1"
TERMINAL = frozenset({"finished", "failed", "cancelled"})
_READY = frozenset({"media_prepared", "analysis_incomplete"})


def _clock() -> str:
    return datetime.now(UTC).isoformat()


def _input(message: str, code: str = "input.analysis_start") -> AppError:
    return AppError(code, message, ExitCode.INPUT)


def _missing() -> AppError:
    return AppError("analysis.job_not_found", "这个页面里没有这次分析任务。", ExitCode.INPUT)


def _busy() -> AppError:
    return AppError(
        "storage.analysis_busy",
        "这个项目已有分析在跑，请等它结束或先停止。",
        ExitCode.STORAGE,
    )


def _request(document: object) -> tuple[str, str, str]:
    if (
        type(document) is not dict
        or set(document) != {"project", "runId", "confirmedMaxCny", "consent"}
        or document.get("consent") is not True
    ):
        raise _input("请先勾选同意，并确认这条任务的费用上限。还没有开始分析。")
    project = document["project"]
    run_id = document["runId"]
    confirmed = document["confirmedMaxCny"]
    if (
        type(project) is not str
        or type(run_id) is not str
        or type(confirmed) is not str
        or not project.strip()
        or not run_id.strip()
        or len(run_id) > 128
        or "\0" in run_id
        or not confirmed.strip()
        or len(confirmed) > 64
    ):
        raise _input("请填写项目、任务和已确认的费用上限。还没有开始分析。")
    return project, run_id, confirmed


def _blocker_sentence(task: dict[str, object]) -> str | None:
    blockers = task.get("continuationBlockers")
    if type(blockers) is not list or any(type(item) is not str for item in blockers):
        return "任务状态无法核对。"
    texts = [blocker_text(item) for item in blockers]
    if task.get("requiresRetryConfirmation") is True and "explicit_retry_required" not in blockers:
        texts.append(blocker_text("explicit_retry_required"))
    if (
        texts
        or task.get("nextAction") != "analyze"
        or task.get("requiresRetryConfirmation") is not False
    ):
        return "；".join(texts) if texts else "请先核对最新任务状态。"
    return None


def _start_block(task: dict[str, object]) -> tuple[str, str] | None:
    phase = task.get("phase")
    if phase == "completed":
        return ("analysis.already_complete", "这段录像已经分析完了，回到素材页就能按内容搜索。")
    sentence = _blocker_sentence(task)
    if sentence:
        return ("analysis.not_ready", f"现在还不能开始分析：{sentence}")
    if phase == "preparation_incomplete" or task.get("nextAction") == "prepare_media":
        return ("analysis.not_ready", "现在还不能开始分析：素材还没准备完，请先继续导入。")
    if phase not in _READY:
        return ("analysis.not_ready", "现在还不能开始分析：请先核对最新任务状态。")
    return None


def _require_ready(task: dict[str, object], run_id: str, confirmed: str) -> None:
    if task.get("runId") != run_id:
        raise _input("返回的任务和要分析的录像不一致，没有开始。")
    blocked = _start_block(task)
    if blocked:
        raise _input(blocked[1], blocked[0])
    configuration = task.get("configuration")
    cap = configuration.get("maxCostCny") if type(configuration) is dict else None
    if type(cap) is not str or cap != confirmed:
        raise _input(
            "确认的费用上限和这条任务保存的上限不一致，没有开始分析。",
            "analysis.cost_mismatch",
        )


def _one_task(payload: dict[str, object], run_id: str) -> dict[str, object]:
    tasks = payload.get("tasks")
    if type(tasks) is not list or len(tasks) != 1 or type(tasks[0]) is not dict:
        raise AppError("storage.run_missing", "找不到要分析的任务。", ExitCode.INPUT, run_id)
    return cast(dict[str, object], tasks[0])


async def _prepare(project: Path, run_id: str, confirmed: str) -> PreparedAnalyze:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        task = _one_task(await tasks_payload(store, limit=1, run_id=run_id), run_id)
        _require_ready(task, run_id, confirmed)
        stored = await store.load_run(run_id)
    finally:
        await store.close()
    # Resume keeps the saved video, cap and pipeline. The page cannot raise the cap.
    return PreparedAnalyze(stored.asset.source_path, project, None, None, run_id, False, "stop-v1")


async def _read_task(project: Path, run_id: str) -> dict[str, object] | None:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        return _one_task(await tasks_payload(store, limit=1, run_id=run_id), run_id)
    except AppError:
        return None
    finally:
        await store.close()


def _outcome(outcome: AnalyzeOutcome) -> dict[str, object]:
    return {
        "runId": outcome.run_id,
        "status": "completed",
        "mediaId": outcome.media_id,
        "eventCount": outcome.event_count,
        "transcriptCount": outcome.transcript_count,
    }


def _failure(error: AppError) -> dict[str, object]:
    return {
        "code": error.code,
        "message": error.message,
        "exitCode": int(error.exit_code),
        "runId": error.run_id,
    }


def _cancelled(error: AppError) -> bool:
    return error.exit_code == ExitCode.CANCELLED or error.code.endswith(".cancelled")


@dataclass
class _Job:
    job_id: str
    project: Path
    run_id: str
    confirmed: str
    prepared: PreparedAnalyze
    thread: threading.Thread | None = None
    loop: asyncio.AbstractEventLoop | None = None
    task: asyncio.Task[AnalyzeOutcome] | None = None
    status: str = "queued"
    cancel_requested: bool = False
    result: dict[str, object] | None = None
    error: dict[str, object] | None = None
    started_at: str = field(default_factory=_clock)
    updated_at: str = field(default_factory=_clock)


class AnalysisJobs:
    def __init__(self, repository: Path) -> None:
        self.repository = repository.resolve()
        self._lock = threading.RLock()
        self._jobs: dict[str, _Job] = {}
        self._closed = False

    def submit(self, document: object) -> dict[str, object]:
        project_reference, run_id, confirmed = _request(document)
        from gamingcreator.ui.server import resolve_project

        project = resolve_project(self.repository, project_reference)
        prepared = asyncio.run(_prepare(project, run_id, confirmed))
        job = _Job(uuid4().hex, project, run_id, confirmed, prepared)
        with self._lock:
            if self._closed:
                raise _input("工作台已关闭，不能再开始分析。", "analysis.closed")
            if self._live(project):
                raise _busy()
            self._evict()
            self._jobs[job.job_id] = job
            job.thread = threading.Thread(
                target=self._run, args=(job,), name=f"analysis-{job.job_id}", daemon=True
            )
            job.thread.start()
            view = self._view(job, project_reference)
        return self._with_task(view, project, run_id)

    def get(self, project_reference: str, job_id: str) -> dict[str, object]:
        from gamingcreator.ui.server import resolve_project

        project = resolve_project(self.repository, project_reference)
        with self._lock:
            job = self._owned(project, job_id)
            view = self._view(job, project_reference)
            run_id = job.run_id
        return self._with_task(view, project, run_id)

    def get_for_run(self, project_reference: str, run_id: str) -> dict[str, object]:
        from gamingcreator.ui.server import resolve_project

        project = resolve_project(self.repository, project_reference)
        with self._lock:
            job = self._latest(project, run_id)
            view = self._view(job, project_reference)
        return self._with_task(view, project, run_id)

    def cancel(self, project_reference: str, job_id: str) -> dict[str, object]:
        from gamingcreator.ui.server import resolve_project

        project = resolve_project(self.repository, project_reference)
        with self._lock:
            job = self._owned(project, job_id)
            if job.status not in TERMINAL:
                job.cancel_requested = True
                job.status = "cancelling"
                job.updated_at = _clock()
                task, loop = job.task, job.loop
                if (
                    task is not None
                    and loop is not None
                    and not loop.is_closed()
                    and not task.done()
                ):
                    loop.call_soon_threadsafe(task.cancel)
            view = self._view(job, project_reference)
            run_id = job.run_id
        return self._with_task(view, project, run_id)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            jobs = list(self._jobs.values())
        for job in jobs:
            if job.status not in TERMINAL:
                self.cancel(str(job.project), job.job_id)
        for job in jobs:
            if job.thread is not None:
                job.thread.join(5)

    def _live(self, project: Path) -> bool:
        return any(
            job.project == project and job.status not in TERMINAL for job in self._jobs.values()
        )

    def _evict(self) -> None:
        if len(self._jobs) < 100:
            return
        for identifier, job in list(self._jobs.items()):
            if job.status in TERMINAL:
                del self._jobs[identifier]
                return
        raise _busy()

    def _owned(self, project: Path, job_id: str) -> _Job:
        job = self._jobs.get(job_id) if len(job_id) == 32 else None
        if job is None or job.project != project:
            raise _missing()
        return job

    def _latest(self, project: Path, run_id: str) -> _Job:
        matches = [
            job for job in self._jobs.values() if job.project == project and job.run_id == run_id
        ]
        live = [job for job in matches if job.status not in TERMINAL]
        if not matches:
            raise _missing()
        return live[-1] if live else matches[-1]

    def _view(self, job: _Job, project_reference: str) -> dict[str, object]:
        return deepcopy(
            {
                "schemaVersion": SCHEMA_VERSION,
                "jobId": job.job_id,
                "project": project_reference,
                "runId": job.run_id,
                "confirmedMaxCny": job.confirmed,
                "status": job.status,
                "live": job.thread is not None and job.thread.is_alive(),
                "cancellationRequested": job.cancel_requested,
                "result": job.result,
                "error": job.error,
                "startedAt": job.started_at,
                "updatedAt": job.updated_at,
            }
        )

    def _with_task(self, view: dict[str, object], project: Path, run_id: str) -> dict[str, object]:
        try:
            view["task"] = asyncio.run(_read_task(project, run_id))
        except OSError:
            view["task"] = None
        return view

    def _run(self, job: _Job) -> None:
        async def execute() -> AnalyzeOutcome:
            with self._lock:
                job.loop = asyncio.get_running_loop()
                job.task = asyncio.create_task(
                    execute_analyze(job.prepared, self.repository, allow_reanalysis=False)
                )
                if job.cancel_requested:
                    job.task.cancel()
                else:
                    job.status = "running"
                    job.updated_at = _clock()
                task = job.task
            return await task

        try:
            outcome = asyncio.run(execute())
            with self._lock:
                self._finish(job, outcome)
        except AppError as error:
            with self._lock:
                job.error = _failure(error)
                job.status = "cancelled" if _cancelled(error) else "failed"
        except asyncio.CancelledError:
            with self._lock:
                job.status = "cancelled"
                job.error = {
                    "code": "operation.cancelled",
                    "message": "分析已停止。已经发出的调用仍会计费，不会自动再跑。",
                    "exitCode": int(ExitCode.CANCELLED),
                    "runId": job.run_id,
                }
        except Exception as error:
            with self._lock:
                job.status = "failed"
                job.error = {
                    "code": "analysis.task_failed",
                    "message": f"分析任务异常：{type(error).__name__}",
                    "exitCode": int(ExitCode.ENVIRONMENT),
                    "runId": job.run_id,
                }
        finally:
            with self._lock:
                job.loop = None
                job.task = None
                job.updated_at = _clock()

    def _finish(self, job: _Job, outcome: AnalyzeOutcome) -> None:
        if outcome.run_id != job.run_id:
            job.status = "failed"
            job.error = {
                "code": "analysis.run_identity",
                "message": "分析结果和这条录像对不上，没有改去别的任务。",
                "exitCode": int(ExitCode.INPUT),
                "runId": job.run_id,
            }
            return
        job.result = _outcome(outcome)
        job.status = "finished"
