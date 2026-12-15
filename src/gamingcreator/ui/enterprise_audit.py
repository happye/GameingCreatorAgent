"""Read T10 per-project JSONL for export only. Names remain self-reported, not identities."""

import hashlib
import json
import re
import stat
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from gamingcreator.application.enterprise import (
    audit_event_key,
    merge_audit_rows,
    project_team_key,
    role_of,
    validate_team,
)
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.local_files import read_bounded
from gamingcreator.ui import package_reviews

if TYPE_CHECKING:
    from gamingcreator.ui.creation_jobs import CreationJobs

_COMMON = {"kind", "at", "projectId", "actor", "actorSelfReported", "action", "note"}
_REVIEW = _COMMON | {"packageJobId", "state", "comment", "brandIssues"}
_STATES = {"submit": "pending", "approve": "approved", "reject": "rejected"}


def _invalid() -> AppError:
    return AppError(
        "enterprise.audit_invalid",
        "本机审计记录损坏、无法读取或与项目不符，已停止导出。请核对原记录。",
        ExitCode.STORAGE,
    )


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    row = dict(pairs)
    if len(row) != len(pairs):
        raise _invalid()
    return row


def _reject_number(_number: str) -> Any:
    # Neither T10 record shape contains a number, including inside a team.
    raise _invalid()


def _check_review(row: dict[str, Any]) -> None:
    if (
        set(row) != _REVIEW
        or not isinstance(row["packageJobId"], str)
        or not re.fullmatch("[a-f0-9]{32}", row["packageJobId"])
        or row["action"] not in _STATES
        or row["state"] != _STATES[row["action"]]
        or not isinstance(row["comment"], str)
        or len(row["comment"]) > 1000
        or not isinstance(row["brandIssues"], list)
        or any(not isinstance(issue, str) for issue in row["brandIssues"])
        or (row["action"] == "approve" and row["brandIssues"])
        or (row["action"] == "reject" and not row["comment"].strip())
    ):
        raise _invalid()


def _parse(line: str, project: str) -> dict[str, Any]:
    row = json.loads(
        line,
        object_pairs_hook=_unique,
        parse_constant=_reject_number,
        parse_int=_reject_number,
        parse_float=_reject_number,
    )
    return _checked(row, project)


def _checked(row: Any, project: str) -> dict[str, Any]:
    if (
        not isinstance(row, dict)
        or row.get("projectId") != project
        or row.get("actorSelfReported") is not True
        or row.get("note") != "操作人姓名自报，不是登录账号"
        or any(not isinstance(row.get(k), str) for k in ("actor", "action", "at"))
        or not 1 <= len(row["actor"]) <= 50
        or row["actor"] != row["actor"].strip()
        or datetime.fromisoformat(row["at"]).utcoffset() != timedelta(0)
    ):
        raise _invalid()
    if row.get("kind") == "team_change":
        if set(row) != _COMMON | {"before", "after"} or row["action"] != "set_team":
            raise _invalid()
        after = validate_team(row["after"])
        # A departing owner may transfer ownership to somebody else.
        owners = after if row["before"] is None else validate_team(row["before"])
        if role_of(owners, row["actor"]) != "owner":
            raise _invalid()
    elif row.get("kind") == "review":
        _check_review(row)
    else:
        raise _invalid()
    # Escaped lone surrogates must fail before either HTTP response is built.
    json.dumps(row, ensure_ascii=False).encode("utf-8")
    return row


def _check_package(
    jobs: "CreationJobs", project: str, package: str, binding: dict[str, Any] | None = None
) -> None:
    directory = jobs.safe(jobs.jobs / package)
    if not directory.exists():
        return  # A T10 log can outlive its job.
    raw = read_bounded(jobs.safe(directory / "status.json"), 32_000_000)
    state = json.loads(raw.decode(), object_pairs_hook=_unique, parse_constant=_reject_number)
    if (
        not isinstance(state, dict)
        or state.get("kind") != "package"
        or state.get("projectId") != project
        or state.get("jobId", package) != package
    ):
        raise _invalid()
    if not binding:
        return
    expected = binding["packageReceiptSha256"]
    if state.get("resultReceiptSha256", expected) != expected:
        raise _invalid()
    # No media reads, writes or verification-triggered reconciliation on audit GET.
    receipt = jobs.safe(directory / "result/receipt.json")
    if not receipt.exists():
        return
    data = read_bounded(receipt, 32_000_000)
    if hashlib.sha256(data).hexdigest() != expected:
        raise _invalid()
    row = json.loads(data.decode(), object_pairs_hook=_unique, parse_constant=_reject_number)
    if (
        not isinstance(row, dict)
        or row.get("jobId") != package
        or not isinstance(row.get("files"), dict)
        or row["files"].get("package.zip") != binding["archiveSha256"]
    ):
        raise _invalid()


def load_audit(jobs: "CreationJobs", project: str) -> list[dict[str, Any]]:
    """Validate every input line before merge/dedup or any download headers."""
    try:
        path = jobs.safe(jobs.root / "enterprise" / "audit" / f"{project_team_key(project)}.jsonl")
        try:
            info = path.lstat()
        except FileNotFoundError:
            return []
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise _invalid()
        text = read_bounded(path, 32_000_000).decode("utf-8-sig")
        seen: dict[tuple[object, ...], dict[str, Any]] = {}
        checked: set[str] = set()
        # JSONL is LF/CRLF delimited; splitlines would also split U+2028 inside a comment.
        for line in text.removesuffix("\n").split("\n"):
            row = _parse(line, project)
            key = audit_event_key(row)
            if key in seen and seen[key] != row:
                raise _invalid()
            seen[key] = row
            package = row.get("packageJobId")
            if package and package not in checked:
                _check_package(jobs, project, package)
                checked.add(package)
        return list(seen.values())
    except (AppError, OSError, ValueError, TypeError, RecursionError, OverflowError) as error:
        raise _invalid() from error


def read_history(jobs: "CreationJobs", project: str, job_id: str) -> dict[str, Any] | None:
    # The archive itself may have expired. Validate the receipt shape without
    # reauthorizing the package, and return a storage conflict on bad history.
    try:
        record = package_reviews.load(jobs, project, job_id, None)
        if record:
            _check_package(jobs, project, job_id, record.get("binding"))
        return record
    except (AppError, OSError, ValueError, TypeError, RecursionError, OverflowError) as error:
        raise _invalid() from error


def reconcile_reviews(
    project: str, appended: list[dict[str, Any]], history: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """A fallback may fill a missing log row, never silently contradict it."""
    seen = {audit_event_key(row): row for row in appended}
    for row in history:
        # History only exposes the latest state; older events have None and
        # legacy reviews are unbound. Compare the actual event, not that projection.
        event = {**row, "state": _STATES[row["action"]]}
        try:
            _checked(event, project)
        except (TypeError, ValueError, OverflowError) as error:
            raise _invalid() from error
        key = audit_event_key(event)
        if key in seen and seen[key] != event:
            raise _invalid()
        seen[key] = event
    return merge_audit_rows(appended, history)
