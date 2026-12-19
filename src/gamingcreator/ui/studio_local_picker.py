"""Local Studio project locations and Windows video selection."""

import base64
import ctypes
import json
import ntpath
import os
import re
import stat
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.local_paths import is_link, resolve_existing
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.ui.media_preparation import preparation_project

_FROZEN_BATCH_FILES = ("source-input.json", "analysis-config.json", "plan.json", "receipt.json")
_VIDEO_EXTENSIONS = frozenset(
    {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".ts", ".mts", ".wmv", ".flv"}
)
_NATIVE_PICKER_LOCK = Lock()
_OPEN_VIDEO_DIALOG = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Windows.Forms
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class StudioPickerWindow {
    [DllImport("user32.dll")] static extern IntPtr GetLastActivePopup(IntPtr owner);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr window, IntPtr after,
        int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    public static bool BringForward(IntPtr owner) {
        IntPtr dialog = GetLastActivePopup(owner);
        if (dialog == IntPtr.Zero || dialog == owner) return false;
        SetWindowPos(dialog, new IntPtr(-1), 0, 0, 0, 0, 0x43);
        SetForegroundWindow(dialog);
        return GetForegroundWindow() == dialog;
    }
}
'@
$owner = [Windows.Forms.Form]::new()
$dialog = [Windows.Forms.OpenFileDialog]::new()
$timer = [Windows.Forms.Timer]::new()
try {
    $owner.Text = 'Gaming Creator'
    $owner.StartPosition = 'CenterScreen'
    $owner.FormBorderStyle = 'None'
    $owner.Size = [Drawing.Size]::new(1, 1)
    $owner.Opacity = 0
    $owner.TopMost = $true
    $owner.Show()
    $owner.Activate()
    $dialog.Title = '选择要添加的视频'
    $dialog.InitialDirectory = $env:GAMINGCREATOR_PICKER_DIRECTORY
    $dialog.Filter = $env:GAMINGCREATOR_PICKER_FILTER
    $dialog.Multiselect = $true
    $dialog.CheckFileExists = $true
    $dialog.CheckPathExists = $true
    $timer.Interval = 100
    $timer.Add_Tick({
        if (-not (Get-Process -Id $env:GAMINGCREATOR_PICKER_PARENT_PID -ErrorAction SilentlyContinue)) {
            [Environment]::Exit(1)
        }
        if ($timer.Interval -eq 100 -and [StudioPickerWindow]::BringForward($owner.Handle)) {
            $timer.Interval = 1000
        }
    })
    $timer.Start()
    $paths = @()
    if ($dialog.ShowDialog($owner) -eq [Windows.Forms.DialogResult]::OK) {
        $paths = @($dialog.FileNames)
    }
    ConvertTo-Json -InputObject $paths -Compress
} finally {
    $timer.Dispose()
    $dialog.Dispose()
    $owner.Dispose()
}
"""


def _local_drives() -> list[Path]:
    if not hasattr(ctypes, "windll"):
        raise AppError("picker.platform", "请在 Windows 工作台选择本机视频。", ExitCode.ENVIRONMENT)
    kernel = ctypes.windll.kernel32
    available = kernel.GetLogicalDrives()
    drives = []
    for index, letter in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
        if not available & (1 << index):
            continue
        device = ctypes.create_unicode_buffer(32768)
        name = ctypes.c_wchar_p(f"{letter}:")
        # A SUBST alias can start in a redirected folder even if it reports a fixed drive.
        if not kernel.QueryDosDeviceW(name, device, len(device)) or not device.value.startswith(
            "\\Device\\"
        ):
            continue
        path = f"{letter}:\\"
        if kernel.GetDriveTypeW(ctypes.c_wchar_p(path)) in {2, 3}:
            drives.append(Path(path))
    return drives


def _local_attributes(path: Path) -> int:
    attributes: int = ctypes.windll.kernel32.GetFileAttributesW(ctypes.c_wchar_p(str(path)))
    if attributes == -1:
        raise ctypes.WinError()
    if attributes & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DEVICE):
        raise ValueError("Linked locations are unavailable.")
    return attributes


def _video_folder(value: str, drives: list[Path]) -> Path:
    value = value.replace("\\", "/")
    if len(value) > 8192 or not re.match(r"^[A-Za-z]:/", value):
        raise ValueError("Expected a local drive path.")
    root = Path(value[:2].upper() + "/")
    if root not in drives:
        raise ValueError("Unavailable local drive.")
    parts = value[3:].split("/") if value[3:] else []
    if any(part in {"", ".", ".."} or ntpath.isreserved(part) for part in parts):
        raise ValueError("Invalid path component.")
    path = root
    # Check each ancestor before touching its descendants. Reparse points can lead to a share.
    for part in parts:
        path /= part
        if not _local_attributes(path) & stat.FILE_ATTRIBUTE_DIRECTORY:
            raise ValueError("Expected a folder.")
    return path


def _available_folder(candidate: Path, drives: list[Path]) -> Path | None:
    try:
        return _video_folder(candidate.as_posix(), drives)
    except (OSError, ValueError):
        return None


def _location(path: Path, name: str | None = None) -> dict[str, str]:
    return {"name": name or path.name or path.drive, "path": path.as_posix()}


def _read_video_folder(candidates: list[Path]) -> tuple[Path, list[Path]]:
    for folder in candidates:
        try:
            return folder, sorted(
                folder.iterdir(), key=lambda path: (path.name.casefold(), path.name)
            )
        except OSError:
            continue
    raise OSError("No readable local folder.")


def studio_video_locations(repository: Path, document: object) -> dict[str, object]:
    if (
        not isinstance(document, dict)
        or set(document) != {"folder"}
        or not isinstance(document["folder"], str)
    ):
        raise ValueError("Expected a local video folder.")
    drives = _local_drives()
    samples = _available_folder(repository / "GameVideos", drives)
    home = _available_folder(Path.home(), drives)
    selected = document["folder"]
    try:
        candidates = (
            [_video_folder(selected, drives)]
            if selected
            else [path for path in (samples, home, *drives) if path is not None]
        )
        folder, children = _read_video_folder(candidates)
    except (OSError, ValueError):
        raise AppError(
            "picker.videos", "无法读取这个本机目录，请选择可访问的磁盘或文件夹。", ExitCode.INPUT
        ) from None
    folders = []
    videos = []
    for child in children:
        try:
            attributes = _local_attributes(child)
        except (OSError, ValueError):
            continue
        if attributes & stat.FILE_ATTRIBUTE_DIRECTORY:
            folders.append(_location(child))
        elif child.suffix.lower() in _VIDEO_EXTENSIONS:
            videos.append(_location(child))

    locations = [_location(path) for path in drives]
    if home is not None and home not in drives:
        locations.insert(0, _location(home, "用户目录"))
    if samples is not None and samples != home:
        locations.insert(0, _location(samples, "GameVideos"))
    return {
        "folder": folder.as_posix(),
        "parent": folder.parent.as_posix() if folder != folder.parent else None,
        "locations": locations,
        "folders": folders,
        "videos": videos,
    }


def _open_native_videos(initial: Path) -> list[str]:
    executable = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    command = base64.b64encode(_OPEN_VIDEO_DIALOG.encode("utf-16-le")).decode("ascii")
    patterns = ";".join(f"*{extension}" for extension in sorted(_VIDEO_EXTENSIONS))
    completed = subprocess.run(
        [
            str(executable),
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-STA",
            "-EncodedCommand",
            command,
        ],
        env={
            **os.environ,
            "GAMINGCREATOR_PICKER_DIRECTORY": str(initial),
            "GAMINGCREATOR_PICKER_FILTER": f"视频文件|{patterns}",
            "GAMINGCREATOR_PICKER_PARENT_PID": str(os.getpid()),
        },
        creationflags=subprocess.CREATE_NO_WINDOW,
        capture_output=True,
        encoding="utf-8",
        timeout=300,
        check=True,
    )
    result = json.loads(completed.stdout)
    if not isinstance(result, list) or any(not isinstance(path, str) for path in result):
        raise ValueError("Invalid file dialog response.")
    return result


def studio_native_videos(repository: Path, document: object) -> dict[str, object]:
    if document != {}:
        raise ValueError("Unexpected file dialog request.")
    drives = _local_drives()
    if not drives:
        raise AppError("picker.videos", "找不到可用的本机磁盘。", ExitCode.INPUT)
    if not _NATIVE_PICKER_LOCK.acquire(blocking=False):
        raise AppError("picker.busy", "Windows 文件窗口已打开，请先选片或取消。", ExitCode.INPUT)
    try:
        initial = _available_folder(repository / "GameVideos", drives) or drives[0]
        try:
            selected = _open_native_videos(initial)
        except subprocess.TimeoutExpired:
            raise AppError(
                "picker.timeout",
                "选择已超时，可以重新打开 Windows 文件窗口。",
                ExitCode.ENVIRONMENT,
            ) from None
        except (OSError, UnicodeError, subprocess.SubprocessError, ValueError):
            raise AppError(
                "picker.native",
                "无法打开 Windows 文件窗口。请重试或在工作台浏览目录。",
                ExitCode.ENVIRONMENT,
            ) from None
        if len(selected) > 100:
            raise AppError("picker.limit", "每次最多添加 100 段视频。", ExitCode.INPUT)
        videos = []
        for value in dict.fromkeys(selected):
            file = Path(value)
            folder = _available_folder(file.parent, drives)
            if (
                folder is None
                or ntpath.isreserved(file.name)
                or file.suffix.lower() not in _VIDEO_EXTENSIONS
            ):
                raise AppError("picker.selection", "请选择本机磁盘中的视频。", ExitCode.INPUT)
            try:
                if _local_attributes(folder / file.name) & stat.FILE_ATTRIBUTE_DIRECTORY:
                    raise ValueError("Expected a file.")
            except (OSError, ValueError):
                raise AppError("picker.selection", "所选视频无法读取。", ExitCode.INPUT) from None
            videos.append(_location(folder / file.name))
        return {"videos": videos}
    finally:
        _NATIVE_PICKER_LOCK.release()


def _has_batch_history(project: Path) -> bool:
    directory = project / "media-batches"
    if is_link(directory) or not directory.is_dir():
        return False

    def frozen_batch(batch: Path) -> bool:
        if not re.fullmatch(r"[a-f0-9]{32}", batch.name) or is_link(batch) or not batch.is_dir():
            return False
        try:
            for name in _FROZEN_BATCH_FILES:
                file = batch / name
                info = file.lstat()
                if is_link(file) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    return False
        except OSError:
            return False
        return True

    # Opening the batch catalog checks hashes and state. Browsing only discovers candidates.
    try:
        return any(frozen_batch(batch) for batch in directory.iterdir())
    except OSError:
        return False


def _artifact_directory(repository: Path, folder: str) -> tuple[Path, Path]:
    parts = folder.split("/")
    if (
        parts[0] != "artifacts"
        or len(folder) > 8192
        or any(part in {"", ".", ".."} or any(ch in part for ch in "\\:\0") for part in parts)
    ):
        raise ValueError("Invalid artifact directory.")
    root = resolve_existing(repository)
    target = root.joinpath(*parts)
    resolved = resolve_existing(target)
    if (
        not resolved.is_relative_to(root)
        or resolved.relative_to(root).as_posix() != folder
        or any(
            is_link(path)
            for path in (target, *target.parents)
            if path.is_relative_to(root) and path != root
        )
    ):
        raise ValueError("Invalid artifact directory.")
    return root, resolved


def registered_creation_project(repository: Path, project_id: str) -> Path:
    root, project = _artifact_directory(repository, project_id)
    if (
        preparation_project(root, project_id) != project
        or not (project / "timeline.sqlite3").is_file()
    ):
        raise ValueError("Missing project database.")
    return project


async def create_studio_project(repository: Path, document: object) -> dict[str, object]:
    if (
        not isinstance(document, dict)
        or set(document) != {"project"}
        or not isinstance(document["project"], str)
    ):
        raise ValueError("Expected a project path.")
    project_id = document["project"]
    try:
        root, project = _artifact_directory(repository, project_id)
        if project == root / "artifacts":
            raise ValueError("Project must have a directory name.")
    except (OSError, ValueError):
        raise AppError(
            "picker.folder", "请选择 artifacts 下的本机工作目录。", ExitCode.INPUT
        ) from None
    if project.exists() and not project.is_dir():
        raise AppError(
            "storage.project_exists", "该位置已有文件，请选择项目目录。", ExitCode.STORAGE
        )
    store = await SqliteTimelineStore.open(project, create_empty=True)
    await store.close()
    return {"project": project_id}


def studio_project_locations(repository: Path, folder: str) -> dict[str, object]:
    try:
        root, target = _artifact_directory(repository, folder)
    except (OSError, ValueError):
        raise AppError(
            "picker.folder", "请选择 artifacts 下的本机工作目录。", ExitCode.INPUT
        ) from None

    def entry(path: Path) -> dict[str, str]:
        return {"path": path.relative_to(root).as_posix(), "name": path.name}

    def valid_project_path(path: Path) -> bool:
        try:
            return preparation_project(root, str(path)) == path
        except AppError:
            return False

    try:
        if folder == "artifacts" and not target.exists():
            return {"folder": folder, "folders": [], "projects": [], "histories": []}
        children = sorted(
            (path for path in target.iterdir() if not is_link(path) and path.is_dir()),
            key=lambda path: (path.name.casefold(), path.name),
        )
        projects = []
        histories = []
        for path in (target, *children):
            if not valid_project_path(path):
                continue
            if (path / "timeline.sqlite3").is_file():
                project = entry(path)
                # Studio creates the database when an existing folder becomes a project.
                created = getattr((path / "timeline.sqlite3").stat(), "st_birthtime", None)
                if created is not None:
                    project["createdAt"] = datetime.fromtimestamp(created, UTC).isoformat()
                projects.append(project)
            elif _has_batch_history(path):
                histories.append(entry(path))
    except OSError:
        raise AppError(
            "picker.folder", "请选择 artifacts 下的本机工作目录。", ExitCode.INPUT
        ) from None
    return {
        "folder": entry(target)["path"],
        "folders": [entry(path) for path in children],
        "projects": projects,
        "histories": histories,
    }
