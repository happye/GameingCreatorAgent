"""Exclusive local entitlement usage ledger for preparation and analysis minutes."""

from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import re
import stat
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import BinaryIO, TypedDict, cast

from gamingcreator.application.entitlements import (
    EntitlementError,
    month_key,
    plan_of,
    require_analysis_minutes,
    require_preparation_minutes,
)
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.media import MediaAsset
from gamingcreator.infrastructure.local_files import read_bounded
from gamingcreator.infrastructure.local_paths import is_link

SCHEMA = "entitlement-usage-v1"
USAGE_NAME = "entitlement-usage.json"
LOCK_NAME = "entitlement-usage.lock"
_RUN_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}"
_RUN_ID = re.compile(_RUN_ID_PATTERN)
_SHA = re.compile(r"[0-9a-f]{64}")
_ANALYSIS_KEY = re.compile(rf"[0-9a-f]{{64}}:{_RUN_ID_PATTERN}")


class _AnalysisEntry(TypedDict):
    recordedAt: str
    sourceSha256: str
    durationUs: int


class _UsageLock:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._handle: BinaryIO | None = None

    def acquire(self) -> None:
        if self._handle is not None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        try:
            handle = self._path.open("a+b", buffering=0)
        except OSError as error:
            raise AppError(
                "storage.entitlement_usage", "无法打开套餐用量账本锁。", ExitCode.STORAGE
            ) from error
        try:
            handle.seek(0)
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._handle = handle
        except OSError as error:
            handle.close()
            if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise AppError(
                    "storage.entitlement_usage_busy",
                    "套餐用量账本正被占用，请稍后重试。",
                    ExitCode.STORAGE,
                ) from error
            raise AppError(
                "storage.entitlement_usage", "无法锁定套餐用量账本。", ExitCode.STORAGE
            ) from error

    def release(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            handle.close()


@contextmanager
def _locked(creations_root: Path) -> Iterator[None]:
    path = creations_root / LOCK_NAME
    if any(is_link(entry) for entry in (*reversed(path.parents), path)):
        raise AppError("storage.entitlement_usage", "套餐用量锁不能使用链接。", ExitCode.STORAGE)
    lock = _UsageLock(path)
    lock.acquire()
    try:
        yield
    finally:
        lock.release()


def usage_path(creations_root: Path) -> Path:
    return creations_root / USAGE_NAME


def preparation_key(project: Path, paths: list[Path]) -> str:
    payload = json.dumps(
        {
            "project": str(project.resolve()),
            "paths": [str(path.resolve()) for path in sorted(paths, key=lambda item: str(item))],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def probe_duration_seconds(repository: Path, media: Path) -> float:
    """Read container duration with the project-local ffprobe (sync, no download)."""
    ffprobe = repository.resolve() / ".tools" / "ffmpeg" / "bin" / "ffprobe.exe"
    if not ffprobe.is_file():
        raise AppError(
            "environment.ffmpeg", "本机 ffprobe 不可用，无法计量准备分钟。", ExitCode.ENVIRONMENT
        )
    try:
        completed = subprocess.run(
            [
                str(ffprobe),
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(media),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )
    except OSError as error:
        raise AppError(
            "environment.ffmpeg", "无法启动 ffprobe 计量录像时长。", ExitCode.ENVIRONMENT
        ) from error
    if completed.returncode != 0:
        raise AppError(
            "input.media_probe",
            f"无法读取录像时长：{media.name}",
            ExitCode.INPUT,
        )
    try:
        duration = Fraction(json.loads(completed.stdout)["format"]["duration"])
    except (TypeError, ValueError, KeyError, ZeroDivisionError) as error:
        raise AppError(
            "input.media_probe",
            f"录像时长无效：{media.name}",
            ExitCode.INPUT,
        ) from error
    if duration <= 0:
        raise AppError(
            "input.media_probe",
            f"录像时长无效：{media.name}",
            ExitCode.INPUT,
        )
    return float(duration)


def _empty_document() -> dict[str, object]:
    return {"schemaVersion": SCHEMA, "months": {}}


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Duplicate usage ledger field.")
    return value


def _seconds(value: object, *, allow_zero: bool = False) -> float:
    if type(value) not in (int, float):
        raise ValueError("Expected numeric seconds.")
    try:
        seconds = float(cast(float, value))
    except OverflowError:
        raise ValueError("Invalid preparation duration.") from None
    if not math.isfinite(seconds) or seconds < 0 or (not allow_zero and seconds == 0):
        raise ValueError("Invalid preparation duration.")
    return seconds


def _entry_month(stamp: object) -> str:
    if type(stamp) is not str or datetime.fromisoformat(stamp).utcoffset() != UTC.utcoffset(None):
        raise ValueError("Expected UTC preparation timestamp.")
    return month_key(stamp)


def _validate_preparation(months: dict[str, object]) -> None:
    for month, row in months.items():
        if (
            not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", month)
            or month.startswith("0000-")
            or type(row) is not dict
            or set(row) != {"preparationSeconds", "entries"}
            or type(row["entries"]) is not list
        ):
            raise ValueError("Invalid preparation month.")
        expected = _seconds(row["preparationSeconds"], allow_zero=True)
        keys: set[str] = set()
        total = 0.0
        for entry in row["entries"]:
            if (
                type(entry) is not dict
                or set(entry) != {"key", "seconds", "recordedAt"}
                or type(entry["key"]) is not str
                or not entry["key"].strip()
                or entry["key"] in keys
                or _entry_month(entry["recordedAt"]) != month
            ):
                raise ValueError("Invalid preparation entry.")
            keys.add(entry["key"])
            # v1 has always accumulated these floats in insertion order. Do
            # not use sum() or fsum(): both may change the persisted result.
            total += _seconds(entry["seconds"])
        if total != expected:
            raise ValueError("Preparation total does not match its entries.")


def _load_unlocked(path: Path) -> dict[str, object]:
    try:
        if is_link(path):
            raise ValueError("Linked ledger.")
        if not path.exists():
            return _empty_document()
        if not path.is_file():
            raise ValueError("Not a regular file.")
        raw = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object)
        if (
            type(raw) is not dict
            or raw.get("schemaVersion") != SCHEMA
            or raw.keys() - {"schemaVersion", "months", "analysisRuns"}
            or type(raw.get("months")) is not dict
        ):
            raise ValueError("Invalid ledger format.")
        _validate_preparation(raw["months"])
        return raw
    except (OSError, ValueError, RecursionError, OverflowError):
        raise AppError(
            "storage.entitlement_usage", "套餐用量账本损坏，请保留文件并检查。", ExitCode.STORAGE
        ) from None


def _write_unlocked(path: Path, document: dict[str, object]) -> None:
    # Both meters share the document. Never persist over a corrupt sibling.
    if "analysisRuns" in document:
        _analysis_entries(document)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(document, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(payload, encoding="utf-8")
    os.replace(temporary, path)


def preparation_seconds_this_month(creations_root: Path, now: str | None = None) -> float:
    stamp = now or datetime.now(UTC).isoformat()
    month = month_key(stamp)
    with _locked(creations_root):
        document = _load_unlocked(usage_path(creations_root))
        months = document["months"]
        assert isinstance(months, dict)
        return float(months[month]["preparationSeconds"]) if month in months else 0.0


def preparation_minutes_this_month(creations_root: Path, now: str | None = None) -> float:
    return preparation_seconds_this_month(creations_root, now) / 60.0


def has_preparation_entry(creations_root: Path, key: str, now: str | None = None) -> bool:
    stamp = now or datetime.now(UTC).isoformat()
    month = month_key(stamp)
    with _locked(creations_root):
        document = _load_unlocked(usage_path(creations_root))
        months = document["months"]
        assert isinstance(months, dict)
        return month in months and any(item["key"] == key for item in months[month]["entries"])


def record_preparation_if_new(
    creations_root: Path,
    *,
    key: str,
    seconds: float,
    selection: dict[str, object] | None = None,
    now: str | None = None,
) -> bool:
    """Record preparation seconds once per key this calendar month.

    Policy: minutes are reserved when a new prepare submit is accepted (before the
    batch runs). Check the cap under the same lock as the append. Failed batches still
    count. Resume with the same key does not add.
    Returns True when a new entry was written.
    """
    if type(key) is not str or not key.strip():
        raise ValueError("Invalid preparation key.")
    seconds = _seconds(seconds)
    stamp = datetime.now(UTC).isoformat() if now is None else now
    month = _entry_month(stamp)
    with _locked(creations_root):
        path = usage_path(creations_root)
        document = _load_unlocked(path)
        months = document["months"]
        assert isinstance(months, dict)
        row = months.setdefault(month, {"preparationSeconds": 0.0, "entries": []})
        entries = row["entries"]
        if any(item["key"] == key for item in entries):
            return False
        total = float(row["preparationSeconds"])
        updated = _seconds(total + seconds)
        if updated <= total:
            raise ValueError("Preparation seconds too small to record.")
        require_preparation_minutes(selection, total / 60.0, seconds / 60.0)
        entries.append(
            {
                "key": key,
                "seconds": float(seconds),
                "recordedAt": stamp,
            }
        )
        row["preparationSeconds"] = updated
        _write_unlocked(path, document)
        return True


def _analysis_entries(document: dict[str, object]) -> dict[str, _AnalysisEntry]:
    entries = document.setdefault("analysisRuns", {})
    try:
        if not isinstance(entries, dict):
            raise ValueError
        for run_id, row in entries.items():
            if (
                not isinstance(run_id, str)
                or _ANALYSIS_KEY.fullmatch(run_id) is None
                or not isinstance(row, dict)
                or set(row) != {"recordedAt", "sourceSha256", "durationUs"}
                or not isinstance(row["sourceSha256"], str)
                or _SHA.fullmatch(row["sourceSha256"]) is None
                or type(row["durationUs"]) is not int
                or row["durationUs"] <= 0
                or not isinstance(row["recordedAt"], str)
                or datetime.fromisoformat(row["recordedAt"]).utcoffset() != UTC.utcoffset(None)
            ):
                raise ValueError
    except (ValueError, OverflowError) as error:
        raise AppError(
            "storage.analysis_usage", "本机分析用量账本损坏。", ExitCode.STORAGE
        ) from error
    return cast(dict[str, _AnalysisEntry], entries)


def _analysis_usage(entries: dict[str, _AnalysisEntry], month: str) -> tuple[int, int]:
    matching = [
        item["durationUs"] for item in entries.values() if month_key(item["recordedAt"]) == month
    ]
    return sum(matching), len(matching)


def analysis_usage_this_month(creations_root: Path, now: str) -> tuple[int, int]:
    """Return admitted source microseconds and count for this UTC month."""
    with _locked(creations_root):
        document = _load_unlocked(usage_path(creations_root))
        return _analysis_usage(_analysis_entries(document), month_key(now))


def _invalid_number(value: str) -> object:
    raise ValueError("Invalid plan number.")


def load_selection(creations_root: Path) -> dict[str, object] | None:
    """Only a missing file means the founder default. Never repair on read."""
    path = creations_root / "entitlement.json"
    try:
        if any(is_link(entry) for entry in (*reversed(path.parents), path)):
            raise ValueError("Linked plan.")
        try:
            info = path.lstat()
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            raise ValueError("Invalid plan file.")
        selection = json.loads(
            read_bounded(path, 16_384).decode("utf-8-sig"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_number,
        )
        if type(selection) is not dict or selection.keys() - {"plan", "billing", "selectedAt"}:
            raise ValueError("Invalid plan fields.")
        plan_of(selection)
        if selection.get("billing", "none-local-evaluation") != "none-local-evaluation":
            raise ValueError("Invalid evaluation mode.")
        if "selectedAt" in selection:
            _entry_month(selection["selectedAt"])
        return selection
    except (OSError, ValueError, RecursionError, OverflowError):
        raise AppError(
            "storage.entitlement_usage",
            "本机套餐记录无法核对，请保留原文件并检查。",
            ExitCode.STORAGE,
        ) from None


def _analysis_plan(creations_root: Path) -> str:
    return plan_of(load_selection(creations_root))


def admit_workspace_analysis(
    repository: Path, project: Path, run_id: str, asset: MediaAsset
) -> None:
    """Reserve source duration once per project and run, across months and retries."""
    repository, project = repository.resolve(), project.resolve()
    creations = repository / ".cache/workspace/creations"
    if (
        _RUN_ID.fullmatch(run_id) is None
        or _SHA.fullmatch(asset.sha256) is None
        or asset.duration_us <= 0
    ):
        raise AppError("input.analysis_usage", "分析任务身份无法核对。", ExitCode.INPUT, run_id)
    if project.is_relative_to(repository):
        scope = f"workspace:{os.path.normcase(str(project.relative_to(repository)))}"
    else:
        scope = f"external:{os.path.normcase(str(project))}"
    key = f"{hashlib.sha256(scope.encode()).hexdigest()}:{run_id}"
    with _locked(creations):
        plan = _analysis_plan(creations)
        path = usage_path(creations)
        document = _load_unlocked(path)
        entries = _analysis_entries(document)
        if (entry := entries.get(key)) is not None:
            if (entry["sourceSha256"], entry["durationUs"]) != (asset.sha256, asset.duration_us):
                raise AppError(
                    "storage.analysis_usage",
                    "已受理任务的原片身份不一致。",
                    ExitCode.STORAGE,
                    run_id,
                )
            return
        stamp = datetime.now(UTC).isoformat()
        used, _ = _analysis_usage(entries, month_key(stamp))
        try:
            require_analysis_minutes(plan, used, asset.duration_us)
        except EntitlementError as error:
            raise AppError(
                "entitlement.analysis_minutes", str(error), ExitCode.BUDGET, run_id
            ) from error
        entries[key] = {
            "recordedAt": stamp,
            "sourceSha256": asset.sha256,
            "durationUs": asset.duration_us,
        }
        _write_unlocked(path, document)
