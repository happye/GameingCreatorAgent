"""Project-local visibility for registered source footage in Studio."""

import re
import stat
from pathlib import Path

from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.local_paths import is_link, resolve_existing

SOURCE_SHA = re.compile(r"[0-9a-f]{64}")


def _directory(project: Path) -> Path:
    path = project / ".studio-removed-materials"
    if is_link(path) or resolve_existing(path) != path:
        raise OSError("Invalid Studio materials directory")
    return path


def _marker_exists(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_size != 0 or info.st_nlink != 1 or is_link(path):
        raise OSError("Invalid Studio materials marker")
    return True


def removed_sources(project: Path) -> set[str]:
    try:
        return {
            entry.name
            for entry in _directory(project).iterdir()
            if SOURCE_SHA.fullmatch(entry.name) and _marker_exists(entry)
        }
    except FileNotFoundError:
        return set()
    except OSError as error:
        raise AppError(
            "storage.studio_materials", "无法读取已移除素材。", ExitCode.STORAGE
        ) from error


def set_source_removed(project: Path, source_sha: str, removed: bool) -> None:
    if not SOURCE_SHA.fullmatch(source_sha):
        raise ValueError("Invalid source identity")
    try:
        directory = _directory(project)
        marker = directory / source_sha
        if removed:
            directory.mkdir(exist_ok=True)
            # Each source has its own atomic entry. Concurrent updates of other sources
            # never merge a read/modify/write snapshot of the whole project catalog.
            try:
                with marker.open("xb"):
                    pass
            except FileExistsError:
                _marker_exists(marker)
        elif _marker_exists(marker):
            marker.unlink(missing_ok=True)
    except OSError as error:
        raise AppError(
            "storage.studio_materials", "无法保存素材状态，请重试。", ExitCode.STORAGE
        ) from error
