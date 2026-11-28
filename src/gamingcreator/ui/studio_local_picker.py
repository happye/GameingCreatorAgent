"""Local Studio project locations and Windows video selection."""

import ctypes
import ntpath
import re
import stat
from pathlib import Path
from threading import Lock

from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.local_paths import is_link, resolve_existing
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.ui.media_preparation import preparation_project
from gamingcreator.ui.windows_file_dialog import select_windows_paths

_FROZEN_BATCH_FILES = ("source-input.json", "analysis-config.json", "plan.json", "receipt.json")
_VIDEO_EXTENSIONS = frozenset(
    {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".ts", ".mts", ".wmv", ".flv"}
)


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


_PICKER_LOCK = Lock()


def _project_folder(repository: Path, selected: str) -> str:
    root = resolve_existing(repository)
    source = Path(selected)
    if not source.is_absolute():
        raise ValueError("Expected an absolute project folder.")
    reference = source.relative_to(root).as_posix()
    _, directory = _artifact_directory(root, reference)
    if not directory.is_dir():
        raise ValueError("Project folder does not exist.")
    return reference


def _selected_video(value: str, drives: list[Path]) -> str:
    path = Path(value)
    folder = _video_folder(path.parent.as_posix(), drives)
    if ntpath.isreserved(path.name) or path.suffix.lower() not in _VIDEO_EXTENSIONS:
        raise ValueError("Unsupported video path.")
    path = folder / path.name
    if _local_attributes(path) & stat.FILE_ATTRIBUTE_DIRECTORY:
        raise ValueError("Expected a video file.")
    return path.as_posix()


def studio_local_picker(repository: Path, document: object) -> dict[str, object]:
    if document == {"kind": "videos"}:
        folders = False
    elif document == {"kind": "project"}:
        folders = True
    else:
        raise ValueError("Expected a local picker kind.")

    if not _PICKER_LOCK.acquire(blocking=False):
        raise AppError("picker.busy", "请先完成或关闭已打开的选择窗口。", ExitCode.INPUT)
    try:
        drives = _local_drives()
        initial = _available_folder(repository / ("artifacts" if folders else "GameVideos"), drives)
        if initial is None:
            initial = _available_folder(repository, drives)
        pattern = ";".join(f"*{extension}" for extension in sorted(_VIDEO_EXTENSIONS))
        try:
            selected = select_windows_paths(initial, folders=folders, file_pattern=pattern)
        except OSError:
            raise AppError(
                "picker.unavailable",
                "无法在当前 Windows 桌面打开选择窗口。请先切回工作台再试。",
                ExitCode.ENVIRONMENT,
            ) from None
        if not selected:
            return {"paths": []}
        try:
            if folders and len(selected) == 1:
                paths = [_project_folder(repository, selected[0])]
            elif not folders:
                paths = [_selected_video(path, drives) for path in selected]
            else:
                raise ValueError("Select one project folder.")
        except (OSError, ValueError):
            message = (
                "请选择仓库 artifacts 下的项目目录。" if folders else "请选择支持的本机视频文件。"
            )
            raise AppError("picker.selection", message, ExitCode.INPUT) from None
        return {"paths": paths}
    except ValueError:
        raise AppError("picker.selection", "一次最多选择 100 个视频。", ExitCode.INPUT) from None
    finally:
        _PICKER_LOCK.release()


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
                projects.append(entry(path))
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
