"""Explicit in-UI resume of a saved analysis. Reads never start a model call."""

from __future__ import annotations

import asyncio
import re
import threading
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import cast
from uuid import uuid4

from gamingcreator.application.analysis import AnalyzeOutcome
from gamingcreator.application.analysis_recovery import (
    isolated_resume_quote,
    resume_snapshot_sha256,
)
from gamingcreator.application.analysis_reliability import POLICY, POLICY_STAGE, digest
from gamingcreator.application.analysis_reuse import blocker_text, paid_calls
from gamingcreator.application.inputs import PreparedAnalyze
from gamingcreator.application.storage import RunTaskSnapshot
from gamingcreator.application.tasks import batch_quote_sha256, task_payload, tasks_payload
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.analysis_batch_files import (
    BatchJournal,
    has_batch_owner,
    read_receipt,
    receipt_paths,
)
from gamingcreator.infrastructure.analysis_batch_validation import (
    BATCH_INTERRUPTED_MESSAGE,
    BATCH_LIMIT,
    BATCH_LINKED_SCHEMA_VERSION,
    BATCH_SCHEMA_VERSION,
)
from gamingcreator.infrastructure.analysis_runtime import execute_analyze
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.writer_lock import ProjectWriterLock
from gamingcreator.ui.analysis_gap_repair import execute_gap_repair, get_repair_state
from gamingcreator.ui.analysis_window_reuse import (
    check_reuse_quote,
    execute_reuse,
    missing_preview,
    require_fresh_batch_item,
    reuse_plan,
)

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


@dataclass(frozen=True)
class _BatchItem:
    run_id: str
    cap: str
    quote: str
    missing: bool


def _batch_request(document: object) -> tuple[str, list[_BatchItem], str | None]:
    if (
        type(document) is not dict
        or set(document) - {"resumesBatchId"} != {"project", "items", "consent"}
        or document["consent"] is not True
        or type(document["items"]) is not list
        or not 1 <= len(document["items"]) <= BATCH_LIMIT
    ):
        raise _input(f"请选择 1 至 {BATCH_LIMIT} 段素材并确认费用，批量分析尚未开始。")
    parent = document.get("resumesBatchId")
    if "resumesBatchId" in document and (
        type(parent) is not str or not re.fullmatch(r"[a-f0-9]{32}", parent)
    ):
        raise _input("请从原批次重新核对未发送项。", "analysis.batch_resume_invalid")
    items = []
    for item in document["items"]:
        key = (
            "missingQuoteSha256"
            if type(item) is dict and "missingQuoteSha256" in item
            else "quoteSha256"
        )
        if (
            type(item) is not dict
            or set(item) != {"runId", "confirmedMaxCny", key}
            or type(item[key]) is not str
            or not re.fullmatch(r"[a-f0-9]{64}", item[key])
        ):
            raise _input(
                "缺少有效的逐段报价摘要，请刷新工作台并重新核对素材和费用。",
                "analysis.batch_quote_invalid",
            )
        project, run_id, cap = _request(
            {
                "project": document["project"],
                "runId": item["runId"],
                "confirmedMaxCny": item["confirmedMaxCny"],
                "consent": True,
            }
        )
        items.append(_BatchItem(run_id, cap, item[key], key == "missingQuoteSha256"))
    if len({item.run_id for item in items}) != len(items):
        raise _input("同一段素材只能选一次，批量分析尚未开始。")
    return project, items, parent


def _start_block(task: dict[str, object]) -> tuple[str, str] | None:
    phase = task.get("phase")
    if phase == "completed":
        return ("analysis.already_complete", "这段录像已经分析完了，回到素材页就能按内容搜索。")
    stages = task.get("stages")
    if task.get("errorCode") == "provider.schema" or (
        isinstance(stages, list)
        and any(isinstance(stage, dict) and stage.get("id") == POLICY_STAGE for stage in stages)
    ):
        return ("analysis.recovery_required", "请在这段录像的分析卡单独确认安全接续。")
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


def _identity(snapshot: RunTaskSnapshot) -> str:
    run = snapshot.run
    return digest([run.run_id, run.asset.media_id, run.asset.sha256, run.config_hash])


async def _prepare_item(
    project: Path,
    run_id: str,
    confirmed: str,
    *,
    quote: str | None = None,
    missing: bool = False,
    never_sent: bool = False,
) -> tuple[PreparedAnalyze, str, str]:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        rows = (await store.load_task_page(limit=1, run_id=run_id)).tasks
        if len(rows) != 1:
            raise _input("找不到原任务，请重新核对。", "storage.run_missing")
        snapshot = rows[0]
        task = task_payload(snapshot, project=project)
        run_cap = str(snapshot.run.configuration.max_cost_cny)
        _require_ready(task, run_id, run_cap if missing else confirmed)
        if never_sent and paid_calls(snapshot.invocations):
            raise _input(
                "原任务已有调用记录，不纳入未发送项接续。", "analysis.batch_resume_invalid"
            )
        if missing:
            plan = await reuse_plan(store, project, run_id)
            if plan.snapshot_sha256 != resume_snapshot_sha256(snapshot):
                raise _input(
                    "可复用窗口的任务状态已变化，请重新核对。", "analysis.batch_quote_changed"
                )
            assert quote is not None
            await check_reuse_quote(store, project, plan, quote, confirmed)
        elif quote is not None:
            if quote != batch_quote_sha256(project, snapshot, task):
                raise _input(
                    "素材、配置或费用记录已变化，请重新核对后再确认。",
                    "analysis.batch_quote_changed",
                )
            await require_fresh_batch_item(store, project, snapshot)
    finally:
        await store.close()
    prepared = PreparedAnalyze(
        snapshot.run.asset.source_path,
        project,
        None,
        None,
        run_id,
        studio_snapshot_sha256=resume_snapshot_sha256(snapshot),
    )
    return prepared, _identity(snapshot), run_cap


async def _prepare(project: Path, run_id: str, confirmed: str) -> PreparedAnalyze:
    return (await _prepare_item(project, run_id, confirmed))[0]


async def _prepare_recovery(
    project: Path, run_id: str, confirmed: str, quote_sha256: str
) -> PreparedAnalyze:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        quote = await isolated_resume_quote(store, project, run_id)
        if quote["quoteSha256"] != quote_sha256 or quote["maxCostCny"] != confirmed:
            raise _input(
                "接续条件已变化，请刷新分析状态并重新确认。", "analysis.recovery_quote_changed"
            )
        run = await store.load_run(run_id)
        return PreparedAnalyze(run.asset.source_path, project, None, None, run_id, False, POLICY)
    finally:
        await store.close()


async def _read_task(project: Path, run_id: str) -> dict[str, object] | None:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        return _one_task(await tasks_payload(store, limit=1, run_id=run_id), run_id)
    except AppError:
        return None
    finally:
        await store.close()


async def _read_gap(
    project: Path, run_id: str, *, include_source: bool = False
) -> tuple[dict[str, object], Path | None]:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        view = await get_repair_state(store, project, run_id)
        video = None
        if include_source and view.get("status") == "ready":
            video = (await store.load_run(run_id)).asset.source_path
        return view, video
    finally:
        await store.close()


async def _prepare_batch(project: Path, items: list[_BatchItem], parent: str | None) -> list[_Job]:
    jobs = []
    for item in items:
        try:
            prepared, identity, run_cap = await _prepare_item(
                project,
                item.run_id,
                item.cap,
                quote=item.quote,
                missing=item.missing,
                never_sent=parent is not None,
            )
        except AppError as error:
            raise AppError(error.code, error.message, error.exit_code, item.run_id) from error
        jobs.append(
            _Job(
                uuid4().hex,
                project,
                item.run_id,
                item.cap,
                prepared,
                identity=identity,
                batch_quote_sha256=item.quote,
                missing_quote_sha256=item.quote if item.missing else None,
                run_cap=run_cap,
                never_sent=parent is not None,
            )
        )
    return jobs


def _cost(project: Path, run_id: str) -> object:
    try:
        task = asyncio.run(_read_task(project, run_id))
    except (AppError, OSError):
        return None
    return task.get("cost") if task is not None else None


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
class _GapStart:
    original_run_id: str
    quote_sha256: str
    ready_view: dict[str, object]


@dataclass
class _Job:
    job_id: str
    project: Path
    run_id: str
    confirmed: str
    prepared: PreparedAnalyze
    recovery_quote_sha256: str | None = None
    reuse_quote_sha256: str | None = None
    missing_quote_sha256: str | None = None
    gap: _GapStart | None = None
    thread: threading.Thread | None = None
    loop: asyncio.AbstractEventLoop | None = None
    task: asyncio.Task[AnalyzeOutcome] | None = None
    status: str = "queued"
    cancel_requested: bool = False
    result: dict[str, object] | None = None
    error: dict[str, object] | None = None
    started_at: str = field(default_factory=_clock)
    updated_at: str = field(default_factory=_clock)
    identity: str | None = None
    batch_quote_sha256: str | None = None
    run_cap: str | None = None
    never_sent: bool = False


@dataclass
class _Batch:
    batch_id: str
    project: Path
    jobs: list[_Job]
    journal: BatchJournal
    parent: str | None = None
    storage_error: str | None = None
    thread: threading.Thread | None = None
    status: str = "queued"
    cancel_requested: bool = False
    active: _Job | None = None
    costs: dict[str, object] = field(default_factory=dict)


def _unsent(row: dict[str, object]) -> bool:
    return row["jobId"] is None and row["status"] in ("queued", "skipped", "cancelled")


def _continued_items(project: Path, parent: str, newer: list[Path]) -> dict[str, str] | None:
    """An original row can move to a child once; further recovery starts there."""
    moved: dict[str, str] = {}
    for path in newer:
        try:
            child = read_receipt(project, path)
        except AppError:
            # Old results remain readable, but a broken descendant cannot prove this
            # item was never reassigned. Do not authorize a move from the ancestor.
            return None
        if child.get("resumesBatchId") == parent:
            for row in cast(list[dict[str, object]], child["items"]):
                moved[str(row["runId"])] = str(child["batchId"])
    return moved


def _history_moves(
    project: Path, view: dict[str, object], newer: list[Path]
) -> dict[str, str] | None:
    if not any(_unsent(row) for row in cast(list[dict[str, object]], view["items"])):
        return {}
    moved = _continued_items(project, str(view["batchId"]), newer)
    if moved is None:
        view["continuationUnavailable"] = True
    return moved


def _require_parent(project: Path, parent: str, jobs: list[_Job]) -> None:
    paths = receipt_paths(project)
    index = next((i for i, path in enumerate(paths) if path.stem[21:] == parent), None)
    error = _input(
        "仅可按原批次顺序接续未发送且未转入后续批次的录像，请重新核对。",
        "analysis.batch_resume_invalid",
    )
    if index is None:
        raise error
    view = read_receipt(project, paths[index])
    moved = _continued_items(project, parent, paths[:index])
    if moved is None:
        raise error
    rows = cast(list[dict[str, object]], view["items"])
    by_run = {job.run_id: job for job in jobs}
    selected = [row for row in rows if _unsent(row) and row["runId"] in by_run]
    if [row["runId"] for row in selected] != list(by_run) or by_run.keys() & moved.keys():
        raise error
    for row in selected:
        job = by_run[str(row["runId"])]
        if row["identity"] != job.identity or Decimal(
            str(row.get("runMaxCostCny", row["confirmedMaxCny"]))
        ) != Decimal(str(job.run_cap)):
            raise error


def _restore_batch(project: Path, reference: str, path: Path) -> dict[str, object]:
    view = read_receipt(project, path)
    if view["status"] not in TERMINAL:
        owned = has_batch_owner(project) and receipt_paths(project)[:1] == [path]
        # The original owner may have committed its terminal state during the lock probe.
        view = read_receipt(project, path)
        if view["status"] not in TERMINAL:
            view["externalActive"] = owned
            if not owned:
                view["status"] = "interrupted"
    view.update(project=reference, restored=True)
    return view


async def _refresh_items(
    project: Path, view: dict[str, object], moved: dict[str, str] | None
) -> None:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        for row in cast(list[dict[str, object]], view["items"]):
            if view.get("restored") and not view.get("externalActive"):
                if row["status"] in ("running", "cancelling"):
                    row["status"] = "unknown"
                elif row["status"] == "queued" or (
                    row["status"] == "cancelled" and row["jobId"] is None
                ):
                    row["status"] = "skipped"
            run_id = str(row["runId"])
            identity = row.pop("identity")
            try:
                page = await store.load_task_page(limit=1, run_id=run_id)
                if (
                    not page.tasks
                    or identity != _identity(page.tasks[0])
                    or Decimal(str(row.get("runMaxCostCny", row["confirmedMaxCny"])))
                    != page.tasks[0].run.configuration.max_cost_cny
                ):
                    row.update(unavailable=True, result=None, cost=None)
                    continue
                task = task_payload(page.tasks[0], project=project)
                row["cost"] = task["cost"]
                row["progress"] = task["progress"]
                row["phaseLabel"] = task["phaseLabel"]
                for key in ("eventCount", "transcriptCount", "pricing", "analysisIssue"):
                    if key in task:
                        row[key] = task[key]
                if row["status"] == "unknown" and task["searchEligible"] is True:
                    # The run can commit before the batch writes its terminal receipt.
                    timeline = await store.load_completed_timeline(run_id)
                    row.update(
                        status="finished",
                        recoveredResult=True,
                        result=_outcome(
                            AnalyzeOutcome(
                                run_id,
                                timeline.run.asset.media_id,
                                len(timeline.events),
                                len(timeline.transcripts),
                            )
                        ),
                    )
                if not view.get("externalActive") and _unsent(row):
                    if moved and run_id in moved:
                        row["continuedBatchId"] = moved[run_id]
                    elif (
                        moved is not None
                        and not paid_calls(page.tasks[0].invocations)
                        and _start_block(task) is None
                    ):
                        row["canRequote"] = True
            except (AppError, OSError, ArithmeticError):
                row.update(unavailable=True, result=None, cost=None)
    finally:
        await store.close()


class AnalysisJobs:
    def __init__(self, repository: Path) -> None:
        self.repository = repository.resolve()
        self._lock = threading.RLock()
        self._jobs: dict[str, _Job] = {}
        self._batches: dict[str, _Batch] = {}
        self._closed = False

    def _gap_job(self, project: Path, run_id: str) -> _Job | None:
        return next(
            (
                job
                for job in reversed(self._jobs.values())
                if job.project == project and job.gap and job.gap.original_run_id == run_id
            ),
            None,
        )

    @staticmethod
    def _gap_job_view(job: _Job, project_reference: str) -> dict[str, object]:
        assert job.gap is not None
        return {
            **job.gap.ready_view,
            "project": project_reference,
            "status": "running" if job.status not in TERMINAL else "failed",
            "quoteSha256": None,
            "error": job.error,
        }

    def gap_state(self, project_reference: str, run_id: str) -> dict[str, object]:
        from gamingcreator.ui.server import resolve_project

        if not re.fullmatch(r"[a-f0-9]{32}", run_id):
            raise _input("补窗运行标识无效。")
        project = resolve_project(self.repository, project_reference)
        with self._lock:
            job = self._gap_job(project, run_id)
            if job and job.status not in TERMINAL:
                return self._gap_job_view(job, project_reference)
        view, _ = asyncio.run(_read_gap(project, run_id))
        if view["status"] in {"pending", "running"}:
            view = self._read_nonlocal_gap(project, run_id, view)
        if job and job.error and not view.get("error"):
            view["error"] = job.error
        return {**view, "project": project_reference}

    @staticmethod
    def _read_nonlocal_gap(
        project: Path, run_id: str, fallback: dict[str, object]
    ) -> dict[str, object]:
        if not (project / ".analysis-writer.lock").is_file():
            return fallback
        owner = ProjectWriterLock(project)
        try:
            owner.acquire()
        except AppError:
            return fallback
        try:
            view, _ = asyncio.run(_read_gap(project, run_id))
            if view["status"] in {"pending", "running"}:
                view["status"] = "interrupted"
                view["error"] = {"message": "补分析曾被中断，请查看已保存费用；刷新不会重新发送。"}
            return view
        finally:
            owner.close()

    def submit_gap(self, document: object) -> dict[str, object]:
        from gamingcreator.ui.server import resolve_project

        if type(document) is not dict or "quoteSha256" not in document:
            raise _input("请先核对本次补分析的费用。")
        fields = document.copy()
        quote = fields.pop("quoteSha256")
        project_reference, run_id, confirmed = _request(fields)
        if (
            not re.fullmatch(r"[a-f0-9]{32}", run_id)
            or type(quote) is not str
            or not re.fullmatch(r"[a-f0-9]{64}", quote)
        ):
            raise _input("补分析确认无效，请刷新状态。")
        project = resolve_project(self.repository, project_reference)
        with self._lock:
            previous = self._gap_job(project, run_id)
            if previous and previous.status not in TERMINAL:
                return self._gap_job_view(previous, project_reference)
        view, video = asyncio.run(_read_gap(project, run_id, include_source=True))
        if view.get("status") != "ready":
            return {**view, "project": project_reference}
        if view.get("quoteSha256") != quote or view.get("maxCostCny") != confirmed or video is None:
            raise _input("补分析条件已变化，请重新核对费用。", "analysis.gap_quote_stale")
        child = view.get("repairRunId")
        if type(child) is not str or not re.fullmatch(r"[a-f0-9]{32}", child) or child == run_id:
            raise _input("补分析版本标识无效。")
        job = _Job(
            uuid4().hex,
            project,
            child,
            confirmed,
            PreparedAnalyze(video, project, None, None, child),
            gap=_GapStart(run_id, quote, view),
        )
        with self._lock:
            previous = self._gap_job(project, run_id)
            if previous and previous.status not in TERMINAL:
                return self._gap_job_view(previous, project_reference)
            self._launch_job(job)
            return self._gap_job_view(job, project_reference)

    def recovery_quote(self, project_reference: str, run_id: str) -> dict[str, object]:
        from gamingcreator.ui.server import resolve_project

        project = resolve_project(self.repository, project_reference)

        async def read() -> dict[str, object]:
            store = await SqliteTimelineStore.open(project, read_only=True)
            try:
                return await isolated_resume_quote(store, project, run_id)
            finally:
                await store.close()

        return {"project": project_reference, **asyncio.run(read())}

    def window_reuse_quote(self, project_reference: str, run_id: str) -> dict[str, object]:
        from gamingcreator.ui.server import resolve_project

        project = resolve_project(self.repository, project_reference)

        async def read() -> dict[str, object]:
            store = await SqliteTimelineStore.open(project, read_only=True)
            try:
                plan = await reuse_plan(store, project, run_id)
                quote = plan.quote_sha256
                matched = len(plan.origins)
                response: dict[str, object] = {
                    "schemaVersion": "analysis-window-reuse-quote-v1",
                    "project": project_reference,
                    "runId": run_id,
                    "sourceSha256": plan.target.asset.sha256,
                    "eligible": quote is not None,
                    "windows": plan.total,
                    "matchedWindows": matched,
                    "quoteSha256": quote,
                    "message": ""
                    if quote
                    else f"找到 {matched}/{plan.total} 段可用记录，还不能直接沿用整段分析。",
                }
                if matched and plan.missing:
                    report, offer = await missing_preview(store, project, plan)
                    response["missing"] = report
                    if offer is not None:
                        response["missingQuote"] = offer
                return response
            finally:
                await store.close()

        return asyncio.run(read())

    def submit_window_reuse(self, document: object) -> dict[str, object]:
        from gamingcreator.ui.server import resolve_project

        confirmed = None
        if type(document) is dict and "missingQuoteSha256" in document:
            document = document.copy()
            missing_quote = document.pop("missingQuoteSha256")
            project_name, run, confirmed = _request(document)
            document = {"project": project_name, "runId": run, "quoteSha256": missing_quote}
        if type(document) is not dict or set(document) != {"project", "runId", "quoteSha256"}:
            raise _input("本机复用需要项目、运行和核对记录。")
        project_reference, run_id, quote = (
            document[key] for key in ("project", "runId", "quoteSha256")
        )
        if (
            type(project_reference) is not str
            or not project_reference.strip()
            or type(run_id) is not str
            or not re.fullmatch(r"[a-f0-9]{32}", run_id)
            or type(quote) is not str
            or not re.fullmatch(r"[a-f0-9]{64}", quote)
        ):
            raise _input("本机复用核对记录无效，请刷新状态。")
        project = resolve_project(self.repository, project_reference)

        async def prepare() -> PreparedAnalyze:
            store = await SqliteTimelineStore.open(project, read_only=True)
            try:
                plan = await reuse_plan(store, project, run_id)
                await check_reuse_quote(store, project, plan, quote, confirmed)
                if confirmed is not None:
                    snapshot = (await store.load_task_page(limit=1, run_id=run_id)).tasks[0]
                    _require_ready(
                        task_payload(snapshot, project=project),
                        run_id,
                        str(plan.target.configuration.max_cost_cny),
                    )
                return PreparedAnalyze(plan.target.asset.source_path, project, None, None, run_id)
            finally:
                await store.close()

        job = _Job(
            uuid4().hex,
            project,
            run_id,
            confirmed or "0",
            asyncio.run(prepare()),
            reuse_quote_sha256=quote if confirmed is None else None,
            missing_quote_sha256=quote if confirmed is not None else None,
        )
        return self._submit_job(job, project_reference)

    def submit(self, document: object) -> dict[str, object]:
        quote_sha256 = None
        if type(document) is dict and "recoveryQuoteSha256" in document:
            document = document.copy()
            quote_sha256 = document.pop("recoveryQuoteSha256")
            if type(quote_sha256) is not str or not re.fullmatch(r"[a-f0-9]{64}", quote_sha256):
                raise _input("接续确认无效，请刷新分析状态。")
        project_reference, run_id, confirmed = _request(document)
        from gamingcreator.ui.server import resolve_project

        project = resolve_project(self.repository, project_reference)
        prepared = asyncio.run(
            _prepare_recovery(project, run_id, confirmed, quote_sha256)
            if quote_sha256 is not None
            else _prepare(project, run_id, confirmed)
        )
        job = _Job(uuid4().hex, project, run_id, confirmed, prepared, quote_sha256)
        return self._submit_job(job, project_reference)

    def _submit_job(self, job: _Job, project_reference: str) -> dict[str, object]:
        with self._lock:
            self._launch_job(job)
            view = self._view(job, project_reference)
        return self._with_task(view, job.project, job.run_id)

    def _launch_job(self, job: _Job) -> None:
        if self._closed:
            raise _input("工作台已关闭，不能再开始分析。", "analysis.closed")
        if self._live(job.project):
            raise _busy()
        self._evict()
        self._jobs[job.job_id] = job
        job.thread = threading.Thread(
            target=self._run, args=(job,), name=f"analysis-{job.job_id}", daemon=True
        )
        job.thread.start()

    def submit_batch(self, document: object) -> dict[str, object]:
        project_reference, items, parent = _batch_request(document)
        from gamingcreator.ui.server import resolve_project

        project = resolve_project(self.repository, project_reference)
        jobs = asyncio.run(_prepare_batch(project, items, parent))
        with self._lock:
            if self._closed:
                raise _input("工作台已关闭，不能再开始分析。", "analysis.closed")
            if self._live(project):
                raise _busy()
            if len(self._batches) >= 100:
                old = next(
                    (key for key, item in self._batches.items() if item.status in TERMINAL), None
                )
                if old is None:
                    raise _busy()
                del self._batches[old]
            identifier = uuid4().hex
            batch = _Batch(identifier, project, jobs, BatchJournal(project, identifier), parent)
            batch.thread = threading.Thread(
                target=self._run_batch,
                args=(batch,),
                name=f"analysis-batch-{batch.batch_id}",
                daemon=True,
            )
            try:
                if parent is not None:
                    _require_parent(project, parent, jobs)
                self._checkpoint(batch)
                batch.thread.start()
            except BaseException:
                batch.journal.owner.close()
                raise
            self._batches[batch.batch_id] = batch
            return self._batch_view(batch, project_reference)

    def get_batch(self, project_reference: str, batch_id: str) -> dict[str, object]:
        return self._read_batch(project_reference, batch_id)

    def get_batch_for_project(self, project_reference: str) -> dict[str, object]:
        return self._read_batch(project_reference, None)

    def cancel_batch(self, project_reference: str, batch_id: str) -> dict[str, object]:
        return self._read_batch(project_reference, batch_id, cancel=True)

    def _read_batch(
        self, project_reference: str, batch_id: str | None, *, cancel: bool = False
    ) -> dict[str, object]:
        from gamingcreator.ui.server import resolve_project

        project = resolve_project(self.repository, project_reference)
        index: int | None = None
        with self._lock:
            batch = (
                self._batches.get(batch_id)
                if batch_id is not None
                else next(
                    (item for item in reversed(self._batches.values()) if item.project == project),
                    None,
                )
            )
            if batch is not None and batch.project != project:
                raise _missing()
            if batch is None and cancel:
                raise _missing()
            if batch is not None and (cancel or batch.status not in TERMINAL):
                if cancel:
                    self._stop_batch(batch)
                view = self._batch_view(batch, project_reference)
                active = batch.active
            else:
                paths = receipt_paths(project)
                index = next(
                    (i for i, p in enumerate(paths) if batch_id is None or p.stem[21:] == batch_id),
                    None,
                )
                if index is None:
                    if batch is not None and batch.storage_error:
                        return self._batch_view(batch, project_reference)
                    raise _missing()
                view = {}
                if batch is not None and batch.journal.path == paths[index]:
                    if not batch.storage_error:
                        read_receipt(project, paths[index])
                    view = self._identified_view(batch, project_reference)
                active = None
        if index is not None:
            if not view:
                view = _restore_batch(project, project_reference, paths[index])
            asyncio.run(_refresh_items(project, view, _history_moves(project, view, paths[:index])))
            if index:
                view["newerBatchId"] = paths[index - 1].stem[21:]
            if index + 1 < len(paths):
                view["olderBatchId"] = paths[index + 1].stem[21:]
            return view
        if active is not None:
            items = cast(list[dict[str, object]], view["items"])
            row = next(item for item in items if item["runId"] == active.run_id)
            row["cost"] = _cost(project, active.run_id)
        return view

    def _batch_view(self, batch: _Batch, project_reference: str) -> dict[str, object]:
        linked = batch.parent is not None or any(job.missing_quote_sha256 for job in batch.jobs)
        return deepcopy(
            {
                "schemaVersion": BATCH_LINKED_SCHEMA_VERSION if linked else BATCH_SCHEMA_VERSION,
                "project": project_reference,
                "batchId": batch.batch_id,
                "createdAt": batch.jobs[0].started_at,
                "status": batch.status,
                "cancellationRequested": batch.cancel_requested,
                "storageError": batch.storage_error,
                **({"resumesBatchId": batch.parent} if linked else {}),
                "items": [
                    {
                        "runId": job.run_id,
                        "confirmedMaxCny": job.confirmed,
                        "status": job.status,
                        "jobId": job.job_id if job.thread is not None else None,
                        "result": job.result,
                        "error": job.error,
                        "cost": batch.costs.get(job.run_id),
                        **(
                            {
                                "mode": "missing" if job.missing_quote_sha256 else "base",
                                "runMaxCostCny": job.run_cap,
                            }
                            if linked
                            else {}
                        ),
                    }
                    for job in batch.jobs
                ],
            }
        )

    def _identified_view(self, batch: _Batch, reference: str) -> dict[str, object]:
        view = self._batch_view(batch, reference)
        for row, job in zip(cast(list[dict[str, object]], view["items"]), batch.jobs, strict=True):
            row["identity"] = job.identity
        return view

    def _checkpoint(self, batch: _Batch) -> None:
        view = self._identified_view(batch, str(batch.project))
        for row in cast(list[dict[str, object]], view["items"]):
            if row["error"]:
                # Provider messages may contain sensitive request details. Store only the code.
                error = cast(dict[str, object], row["error"])
                error["message"] = f"原任务记录为 {error['code']}，请核对当前分析状态。"
        batch.journal.save(view)

    def _save_or_stop(self, batch: _Batch) -> bool:
        try:
            self._checkpoint(batch)
            return True
        except AppError as error:
            batch.storage_error = error.message + (
                " 最新结果未保存。" if batch.status in TERMINAL else " 已停止后续发送。"
            )
            batch.cancel_requested = True
            return False

    def _stop_batch(self, batch: _Batch) -> None:
        if batch.status not in TERMINAL:
            batch.cancel_requested = True
            batch.status = "cancelling"
            if batch.active is not None:
                self._stop_job(batch.active)
            self._save_or_stop(batch)

    def _run_batch(self, batch: _Batch) -> None:
        completed = False
        try:
            self._process_batch(batch)
            completed = True
        finally:
            with self._lock:
                batch.active = None
                if not completed:
                    batch.status = "failed"
                    batch.storage_error = BATCH_INTERRUPTED_MESSAGE
                    for job in batch.jobs:
                        if job.status == "queued":
                            job.status = "skipped"
                        elif job.status not in TERMINAL:
                            job.status = "unknown"
                            self._jobs.pop(job.job_id, None)
                elif batch.cancel_requested or self._closed:
                    for job in batch.jobs:
                        if job.status == "queued":
                            job.status = "cancelled"
                    batch.status = "cancelled"
                else:
                    batch.status = (
                        "finished"
                        if any(job.status == "finished" for job in batch.jobs)
                        else "failed"
                    )
                try:
                    self._save_or_stop(batch)
                finally:
                    batch.journal.owner.close()

    def _process_batch(self, batch: _Batch) -> None:
        for job in batch.jobs:
            with self._lock:
                if self._closed or batch.cancel_requested:
                    break
                try:
                    self._evict()
                except AppError as error:
                    job.status = "failed"
                    job.error = _failure(error)
                    self._save_or_stop(batch)
                    continue
                batch.status = "running"
                batch.active = job
                job.thread = batch.thread
                job.status = "running"
                if not self._save_or_stop(batch):
                    batch.active = None
                    job.thread = None
                    job.status = "skipped"
                    break
                self._jobs[job.job_id] = job
            self._run(job, recheck=True)
            with self._lock:
                self._save_or_stop(batch)
            cost = _cost(batch.project, job.run_id)
            with self._lock:
                batch.costs[job.run_id] = cost
                batch.active = None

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
            self._stop_job(job)
            view = self._view(job, project_reference)
            run_id = job.run_id
        return self._with_task(view, project, run_id)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            for batch in self._batches.values():
                self._stop_batch(batch)
            for job in self._jobs.values():
                self._stop_job(job)
            entries: list[_Job | _Batch] = [*self._jobs.values(), *self._batches.values()]
            threads = {entry.thread for entry in entries if entry.thread is not None}
        for thread in threads:
            thread.join(5)

    def is_active(self, project: Path) -> bool:
        with self._lock:
            return self._live(project)

    def _live(self, project: Path) -> bool:
        return any(
            job.project == project and job.status not in TERMINAL for job in self._jobs.values()
        ) or any(
            batch.project == project and batch.status not in TERMINAL
            for batch in self._batches.values()
        )

    def _stop_job(self, job: _Job) -> None:
        if job.status not in TERMINAL:
            job.cancel_requested = True
            job.status = "cancelling"
            job.updated_at = _clock()
            task, loop = job.task, job.loop
            if task is not None and loop is not None and not loop.is_closed() and not task.done():
                loop.call_soon_threadsafe(task.cancel)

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
                **({"mode": "reuse"} if job.reuse_quote_sha256 is not None else {}),
                **({"mode": "missing"} if job.missing_quote_sha256 is not None else {}),
                "status": job.status,
                "live": job.status not in TERMINAL
                and job.thread is not None
                and job.thread.is_alive(),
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

    def _run(self, job: _Job, *, recheck: bool = False) -> None:
        async def execute() -> AnalyzeOutcome:
            if recheck:
                if not job.batch_quote_sha256:
                    raise _input("缺少批次确认，请重新核对。", "analysis.batch_quote_invalid")
                current = await _prepare_item(
                    job.project,
                    job.run_id,
                    job.confirmed,
                    quote=job.batch_quote_sha256,
                    missing=job.missing_quote_sha256 is not None,
                    never_sent=job.never_sent,
                )
                if current != (job.prepared, job.identity, job.run_cap):
                    raise _input("保存的分析素材已变更，该项没有发送。")
            with self._lock:
                job.loop = asyncio.get_running_loop()
                if job.gap is not None:
                    invocation = execute_gap_repair(
                        job.project,
                        self.repository,
                        job.gap.original_run_id,
                        job.gap.quote_sha256,
                        Decimal(job.confirmed),
                    )
                elif job.missing_quote_sha256 is not None:
                    invocation = execute_reuse(
                        job.prepared, self.repository, job.missing_quote_sha256, job.confirmed
                    )
                elif job.reuse_quote_sha256 is not None:
                    invocation = execute_reuse(
                        job.prepared, self.repository, job.reuse_quote_sha256
                    )
                elif job.recovery_quote_sha256 is not None:
                    invocation = execute_analyze(
                        job.prepared,
                        self.repository,
                        allow_reanalysis=False,
                        recovery_quote_sha256=job.recovery_quote_sha256,
                    )
                else:
                    invocation = execute_analyze(
                        job.prepared, self.repository, allow_reanalysis=False
                    )
                job.task = asyncio.create_task(invocation)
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
