"""Project-local receipts for Studio batches. A receipt never authorizes execution."""

import json
import os
import re
import time
from contextlib import suppress
from pathlib import Path
from typing import cast
from uuid import uuid4

from gamingcreator.application.analysis_reliability import digest
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.file_sharing import retry_file_sharing
from gamingcreator.infrastructure.local_files import MAX_JSON_BYTES, read_bounded
from gamingcreator.infrastructure.local_paths import is_link
from gamingcreator.infrastructure.writer_lock import ProjectWriterLock

_NAME = re.compile(r"([0-9]{20})-([0-9a-f]{32})[.]json")


def _error() -> AppError:
    return AppError(
        "storage.analysis_batch",
        "无法读写批量分析记录，请检查项目目录、可用空间和文件完整性。可从单条录像核对原任务。",
        ExitCode.STORAGE,
    )


def _directory(project: Path) -> Path:
    path = project / "analysis-batches"
    if is_link(path) or is_link(path / ".analysis-writer.lock"):
        raise _error()
    return path


def receipt_paths(project: Path) -> list[Path]:
    directory = _directory(project)
    if not directory.exists():
        return []
    try:
        return sorted(
            (path for path in directory.iterdir() if _NAME.fullmatch(path.name)),
            key=lambda path: path.name,
            reverse=True,
        )
    except OSError:
        raise _error() from None


class BatchJournal:
    def __init__(self, project: Path, batch_id: str) -> None:
        self.project = project
        directory = _directory(project)
        self.owner = ProjectWriterLock(directory)
        try:
            directory.mkdir(exist_ok=True)
            self.owner.acquire()
            previous = receipt_paths(project)
            last = int(previous[0].name[:20]) if previous else 0
            self.path = directory / f"{max(time.time_ns(), last + 1):020d}-{batch_id}.json"
        except (AppError, OSError) as error:
            self.owner.close()
            if isinstance(error, AppError) and error.code == "storage.writer_busy":
                raise AppError(
                    "storage.analysis_busy", "另一个工作台正在分析这个项目。", ExitCode.STORAGE
                ) from None
            raise _error() from None

    def save(self, view: dict[str, object]) -> None:
        directory = _directory(self.project)
        temporary = directory / f".{uuid4().hex}.tmp"
        try:
            encoded = json.dumps(
                {"view": view, "sha256": digest(view)}, ensure_ascii=False, allow_nan=False
            ).encode()
            if len(encoded) > MAX_JSON_BYTES or is_link(self.path):
                raise _error()
            with temporary.open("xb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            retry_file_sharing(lambda: temporary.replace(self.path))
        except (OSError, ValueError, TypeError):
            raise _error() from None
        finally:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)


def read_receipt(project: Path, path: Path) -> dict[str, object]:
    match = _NAME.fullmatch(path.name)
    if not match or path.parent != _directory(project) or is_link(path):
        raise _error()
    try:
        record = json.loads(read_bounded(path))
        view = record["view"]
        if (
            view["schemaVersion"] != "analysis-batch-v1"
            or view["batchId"] != match[2]
            or view["project"] != str(project)
            or digest(view) != record["sha256"]
        ):
            raise _error()
        return cast(dict[str, object], view)
    except (KeyError, ValueError, TypeError, RecursionError):
        raise _error() from None


def has_batch_owner(project: Path) -> bool:
    directory = _directory(project)
    if not (directory / ".analysis-writer.lock").exists():
        return False
    probe = ProjectWriterLock(directory)
    try:
        probe.acquire()
    except AppError as error:
        if error.code == "storage.writer_busy":
            return True
        raise
    finally:
        probe.close()
    return False
