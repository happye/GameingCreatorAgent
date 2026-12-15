"""Local approval records bind a specific verified package. They are not signatures or logins."""

import hashlib
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from gamingcreator.application.creation_proposals import canonical
from gamingcreator.application.enterprise import PERMISSIONS
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.local_files import MAX_JSON_BYTES, read_bounded

if TYPE_CHECKING:
    from gamingcreator.ui.creation_jobs import CreationJobs

SCHEMA = "package-review-v2"
LEGACY_NOTICE = "旧审核没有绑定项目、发布包和归档摘要，仅供查阅。请重新提交审核。"


def _error() -> AppError:
    return AppError(
        "enterprise.review_invalid",
        "审核记录损坏或与本次发布包不符，不能沿用或覆盖。请核对原件或另建发布包。",
        ExitCode.INPUT,
    )


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    row = dict(pairs)
    if len(row) != len(pairs):
        raise _error()
    return row


def _invalid_constant(_value: str) -> Any:
    raise _error()


def _read(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        row = json.loads(
            read_bounded(path).decode("utf-8"),
            object_pairs_hook=_unique,
            parse_constant=_invalid_constant,
        )
    except (OSError, ValueError, RecursionError) as error:
        raise _error() from error
    if not isinstance(row, dict):
        raise _error()
    return row


def _check_event(event: Any) -> None:
    keys = {"at", "actor", "role", "action", "comment", "brandIssues"}
    if (
        not isinstance(event, dict)
        or set(event) != keys
        or any(not isinstance(event[k], str) for k in keys - {"brandIssues"})
        or not event["actor"].strip()
        or event["actor"] != event["actor"].strip()
        or not event["at"].strip()
        or event["action"] not in ("submit", "approve", "reject")
        or event["role"] not in PERMISSIONS[event["action"]]
        or type(event["brandIssues"]) is not list
        or any(type(issue) is not str for issue in event["brandIssues"])
        or (event["action"] == "approve" and event["brandIssues"])
        or (event["action"] == "reject" and not event["comment"].strip())
    ):
        raise _error()


def _check_history(record: Any) -> None:
    if (
        not isinstance(record, dict)
        or set(record) != {"state", "submittedBy", "events"}
        or type(record["events"]) is not list
        or not record["events"]
    ):
        raise _error()
    state, submitter = "", ""
    for event in record["events"]:
        _check_event(event)
        if event["action"] == "submit":
            if state == "pending":
                raise _error()
            state, submitter = "pending", event["actor"]
        else:
            if state != "pending" or event["actor"] == submitter:
                raise _error()
            state = "approved" if event["action"] == "approve" else "rejected"
    if (state, submitter) != (record["state"], record["submittedBy"]):
        raise _error()


def fingerprint(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def binding(jobs: "CreationJobs", job_id: str) -> dict[str, str]:
    package = jobs.package(job_id)  # Verify receipt, lineage, all artifacts and ZIP.
    state = jobs.read(jobs.directory(job_id) / "status.json")
    return {
        "projectId": state["projectId"],
        "packageJobId": job_id,
        "packageReceiptSha256": state["resultReceiptSha256"],
        "archiveSha256": package["artifacts"]["package.zip"]["sha256"],
    }


def _path(jobs: "CreationJobs", job_id: str, *, legacy: bool = False) -> Path:
    directory = jobs.root / "reviews"
    return jobs.safe((directory if legacy else directory / "v2") / (job_id + ".json"))


def load(
    jobs: "CreationJobs", project: str, job_id: str, expected: dict[str, str] | None
) -> dict[str, Any] | None:
    """Only the audit log may read historical events without re-verifying the media."""
    old = _read(_path(jobs, job_id, legacy=True))
    if old is not None:
        _check_history(old)
    envelope = _read(_path(jobs, job_id))
    if envelope is None:
        return (
            {"state": "unbound", "events": old["events"], "notice": LEGACY_NOTICE} if old else None
        )
    digest = envelope.pop("sha256", None)
    identity = envelope.get("binding")
    if (
        set(envelope) != {"schemaVersion", "binding", "review"}
        or envelope["schemaVersion"] != SCHEMA
        or not isinstance(identity, dict)
        or set(identity) != {"projectId", "packageJobId", "packageReceiptSha256", "archiveSha256"}
        or any(
            type(identity[key]) is not str or not re.fullmatch(r"[0-9a-f]{64}", identity[key])
            for key in ("packageReceiptSha256", "archiveSha256")
        )
        or identity.get("projectId") != project
        or identity.get("packageJobId") != job_id
        or (expected is not None and identity != expected)
        or digest != fingerprint(envelope)
    ):
        raise _error()
    record = envelope["review"]
    _check_history(record)
    return {
        **record,
        **({"legacyEvents": old["events"]} if old else {}),
        **({"binding": identity} if expected is None else {}),
    }


def save(jobs: "CreationJobs", identity: dict[str, str], record: dict[str, Any]) -> None:
    _check_history(record)
    envelope = {"schemaVersion": SCHEMA, "binding": identity, "review": record}
    envelope["sha256"] = fingerprint(envelope)
    if len(json.dumps(envelope, ensure_ascii=False).encode("utf-8")) > MAX_JSON_BYTES:
        raise AppError("enterprise.review_limit", "审核记录已满，原记录保留。", ExitCode.INPUT)
    path = _path(jobs, identity["packageJobId"])
    path.parent.mkdir(parents=True, exist_ok=True)
    jobs.save(path, envelope)
