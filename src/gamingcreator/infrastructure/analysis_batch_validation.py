"""Validate persisted v1 snapshots before projecting history or refreshing a ledger.

A batch hash catches corruption, not forgery. No field in a receipt is authority
to send or to settle an invocation. The read-only task snapshot remains authoritative.
"""

import json
import re
from datetime import UTC, datetime
from decimal import Decimal, getcontext
from typing import Any, Never

from gamingcreator.application.analysis_reliability import digest
from gamingcreator.domain.errors import ExitCode

BATCH_SCHEMA_VERSION = "analysis-batch-v1"
BATCH_LINKED_SCHEMA_VERSION = "analysis-batch-v2"
BATCH_LIMIT = 20
BATCH_STORAGE_MESSAGE = (
    "无法读写批量分析记录，请检查项目目录、可用空间和文件完整性。可从单条录像核对原任务。"
)
BATCH_INTERRUPTED_MESSAGE = "批次意外停止，请核对原任务。后续录像没有继续发送。"


def _require(valid: bool) -> None:
    if not valid:
        raise ValueError("Invalid batch receipt")


def _unique(fields: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(fields)
    _require(len(fields) == len(result))
    return result


def _no_float(_: str) -> Never:
    raise ValueError("Batch currency must be stored as text")


def _fields(value: object, keys: str) -> dict[str, Any]:
    if type(value) is not dict or set(value) != set(keys.split()):
        raise ValueError("Invalid batch fields")
    return value


def _text(value: object, limit: int) -> str:
    if type(value) is not str or not value.strip() or "\0" in value or len(value) > limit:
        raise ValueError("Invalid batch text")
    return value


def _count(value: object) -> int:
    if type(value) is not int or not 0 <= value <= 2**63 - 1:
        raise ValueError("Invalid count")
    return value


def _amount(value: object, *, signed: bool = False) -> Decimal:
    # Only str(Decimal) emitted by task_payload; no spaces, separators or NaN.
    text = _text(value, 64)
    number = Decimal(text)
    _require(number.is_finite() and (signed or number >= 0) and str(number) == text)
    context = getcontext()
    _require(context.Etiny() <= number.adjusted() <= context.Emax)
    return number


def _check_cost(value: object, cap: Decimal) -> None:
    cost = _fields(
        value,
        "scope knownCny unknownAttempts knownUnknownReservationCny unknownReservationCny "
        "reservationRecordsComplete committedCny remainingCny remoteRequests remoteFrames billingConfirmed",
    )
    _require(cost["scope"] == "base_analysis" and cost["billingConfirmed"] is False)
    requests = _count(cost["remoteRequests"])
    if cost["remoteFrames"] is not None:
        _count(cost["remoteFrames"])
    known = _amount(cost["knownCny"])
    reserved = _amount(cost["knownUnknownReservationCny"])
    unknown = _count(cost["unknownAttempts"])
    if not unknown:
        _require(reserved == 0)
    if cost["reservationRecordsComplete"] is True:
        _require(unknown <= requests)
        _require(_amount(cost["unknownReservationCny"]) == reserved)
        commitment = known + reserved
        # Remaining may legitimately be negative; never clamp to zero.
        _require(_amount(cost["committedCny"]) == commitment)
        _require(_amount(cost["remainingCny"], signed=True) == cap - commitment)
    else:
        _require(cost["reservationRecordsComplete"] is False and unknown > 0)
        _require(
            all(
                cost[key] is None
                for key in ("unknownReservationCny", "committedCny", "remainingCny")
            )
        )


def _check_outcome(row: dict[str, Any]) -> None:
    status = row["status"]
    if status == "finished":
        result = _fields(row["result"], "runId status mediaId eventCount transcriptCount")
        _require(result["runId"] == row["runId"] and result["status"] == "completed")
        _text(result["mediaId"], 256)
        _count(result["eventCount"])
        _count(result["transcriptCount"])
    else:
        _require(row["result"] is None)
    if status == "failed" or (status == "cancelled" and row["jobId"] is not None):
        error = _fields(row["error"], "code message exitCode runId")
        _require(error["runId"] in (None, row["runId"]))
        code = _text(error["code"], 128)
        _require(re.fullmatch(r"[a-zA-Z0-9_.-]+", code) is not None)
        _require(error["message"] == f"原任务记录为 {code}，请核对当前分析状态。")
        exit_code = ExitCode(_count(error["exitCode"]))
        _require(exit_code != ExitCode.SUCCESS)
        _require(
            (exit_code == ExitCode.CANCELLED or code.endswith(".cancelled"))
            == (status == "cancelled")
        )
    else:
        _require(row["error"] is None)


def _check_item(value: object, linked: bool) -> dict[str, Any]:
    fields = "runId confirmedMaxCny status jobId result error cost identity"
    row = _fields(value, fields + (" mode runMaxCostCny" if linked else ""))
    _text(row["runId"], 128)
    _require(re.fullmatch("[0-9a-f]{64}", row["identity"]) is not None)
    cap = _amount(row["confirmedMaxCny"])
    _require(cap > 0)
    run_cap = cap
    if linked:
        run_cap = _amount(row["runMaxCostCny"])
        _require(row["mode"] in ("base", "missing") and cap <= run_cap)
        _require(row["mode"] == "missing" or cap == run_cap)
    status = row["status"]
    if row["jobId"] is None:
        # Eviction can fail before the worker is assigned.
        _require(status in ("queued", "skipped", "cancelled", "failed") and row["cost"] is None)
    else:
        _require(re.fullmatch("[0-9a-f]{32}", row["jobId"]) is not None)
        _require(status in ("running", "cancelling", "unknown", "failed", "finished", "cancelled"))
        if row["cost"] is not None:
            _require(status in ("failed", "finished", "cancelled"))
            _check_cost(row["cost"], run_cap)
    _check_outcome(row)
    return row


def _check_sequence(view: dict[str, Any], items: list[dict[str, Any]]) -> None:
    _require(len({row["runId"] for row in items}) == len(items))
    started = [row["jobId"] for row in items if row["jobId"] is not None]
    _require(len(set(started)) == len(started))
    # Serial processor: terminal prefix, at most one in-flight item, untouched tail.
    statuses = [row["status"] for row in items]
    tail = False
    for row in items:
        state = row["status"]
        untouched = state in ("queued", "skipped") or (
            state == "cancelled" and row["jobId"] is None
        )
        _require(not tail or untouched)
        tail = untouched or state in ("running", "cancelling", "unknown")
    status, cancelled, warning = view["status"], view["cancellationRequested"], view["storageError"]
    _require(type(cancelled) is bool)
    _require(
        warning in (None, BATCH_INTERRUPTED_MESSAGE, BATCH_STORAGE_MESSAGE + " 已停止后续发送。")
    )
    if status == "failed" and warning == BATCH_INTERRUPTED_MESSAGE:
        _require(not set(statuses).intersection({"running", "cancelling", "queued"}))
        return
    _require(cancelled == (status in ("cancelling", "cancelled")))
    _require(
        warning is None or (cancelled and warning == BATCH_STORAGE_MESSAGE + " 已停止后续发送。")
    )
    _require("unknown" not in statuses and ("skipped" not in statuses or warning is not None))
    if status in ("finished", "failed", "cancelled"):
        _require(not set(statuses).intersection({"queued", "running", "cancelling"}))
        if not cancelled:
            _require(("finished" in statuses) == (status == "finished"))
            _require(all(row["jobId"] is not None or row["status"] == "failed" for row in items))
    else:
        _require(status in ("queued", "running", "cancelling"))
        _require(
            all(row["jobId"] is not None or row["status"] in ("queued", "failed") for row in items)
        )
        if status == "queued":
            _require(not started)
        if status == "running":
            _require(bool(started))


def parse_receipt(raw: bytes, project: str, batch_id: str) -> dict[str, object]:
    record = _fields(
        json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_constant=_no_float,
            parse_float=_no_float,
        ),
        "view sha256",
    )
    doc = record["view"]
    if type(doc) is not dict:
        raise ValueError("Invalid batch view")
    schema = doc.get("schemaVersion")
    linked = schema == BATCH_LINKED_SCHEMA_VERSION
    fields = (
        "schemaVersion project batchId createdAt status cancellationRequested storageError items"
    )
    view = _fields(doc, fields + (" resumesBatchId" if linked else ""))
    _require((linked or schema == BATCH_SCHEMA_VERSION) and view["batchId"] == batch_id)
    _require(view["project"] == project and record["sha256"] == digest(view))
    stamp = datetime.fromisoformat(_text(view["createdAt"], 40))
    _require(stamp.tzinfo == UTC and stamp.isoformat() == view["createdAt"])
    _require(type(view["items"]) is list and 1 <= len(view["items"]) <= BATCH_LIMIT)
    items = [_check_item(item, linked) for item in view["items"]]
    if linked:
        parent = view["resumesBatchId"]
        _require(
            any(row["mode"] == "missing" for row in items)
            if parent is None
            else parent != batch_id and re.fullmatch(r"[a-f0-9]{32}", _text(parent, 32)) is not None
        )
    _check_sequence(view, items)
    return view
