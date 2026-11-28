import asyncio
import os
from pathlib import Path

import pytest

from gamingcreator.domain.errors import AppError
from gamingcreator.ui import studio_local_picker as picker


@pytest.mark.skipif(os.name != "nt", reason="Windows drive paths")
def test_native_picker_returns_verified_files_and_project_directories(tmp_path, monkeypatch):
    samples = tmp_path / "GameVideos"
    samples.mkdir()
    path = samples / "玩法演示.MP4"
    path.touch()
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    drive = Path(path.anchor)
    monkeypatch.setattr(picker, "_local_drives", lambda: [drive])

    selections = [str(path)]

    def choose(directory, *, folders, file_pattern):
        assert directory == (artifacts if folders else samples)
        assert "*.mp4" in file_pattern
        return selections

    monkeypatch.setattr(picker, "select_windows_paths", choose)
    assert picker.studio_local_picker(tmp_path, {"kind": "videos"}) == {"paths": [path.as_posix()]}
    selections[:] = [str(artifacts)]
    assert picker.studio_local_picker(tmp_path, {"kind": "project"}) == {"paths": ["artifacts"]}
    selections[:] = [str(samples)]
    with pytest.raises(AppError, match="artifacts"):
        picker.studio_local_picker(tmp_path, {"kind": "project"})
    selections[:] = ["\\remote\share\video.mp4"]
    with pytest.raises(AppError, match="本机视频"):
        picker.studio_local_picker(tmp_path, {"kind": "videos"})
    selections.clear()
    assert picker.studio_local_picker(tmp_path, {"kind": "videos"}) == {"paths": []}


def test_native_picker_rejects_extra_request_fields(tmp_path: Path):
    with pytest.raises(ValueError, match="local picker kind"):
        picker.studio_local_picker(tmp_path, {"kind": "videos", "path": str(tmp_path)})


def test_browse_project_locations_and_reject_escaping_paths(tmp_path: Path):
    assert picker.studio_project_locations(tmp_path, "artifacts") == {
        "folder": "artifacts",
        "folders": [],
        "projects": [],
        "histories": [],
    }
    parent = tmp_path / "artifacts" / "工作目录"
    project = parent / "已建"
    project.mkdir(parents=True)
    (project / "timeline.sqlite3").touch()
    unrelated = parent / "外链数据库"
    unrelated.mkdir()
    outside = tmp_path / "outside.sqlite3"
    outside.touch()
    os.link(outside, unrelated / "timeline.sqlite3")

    assert picker.studio_project_locations(tmp_path, "artifacts") == {
        "folder": "artifacts",
        "folders": [{"path": "artifacts/工作目录", "name": "工作目录"}],
        "projects": [],
        "histories": [],
    }
    locations = picker.studio_project_locations(tmp_path, "artifacts/工作目录")
    assert locations["projects"] == [{"path": "artifacts/工作目录/已建", "name": "已建"}]
    assert locations["folders"] == [
        {"path": "artifacts/工作目录/外链数据库", "name": "外链数据库"},
        {"path": "artifacts/工作目录/已建", "name": "已建"},
    ]
    assert (
        picker.studio_project_locations(tmp_path, "artifacts/工作目录/已建")["projects"]
        == locations["projects"]
    )

    for folder in ("artifacts/../", "artifacts/missing", str(tmp_path)):
        with pytest.raises(AppError, match="artifacts"):
            picker.studio_project_locations(tmp_path, folder)


def test_frozen_batch_discovered_without_database(tmp_path: Path):
    folder = "artifacts/frozen"
    project = tmp_path / folder
    batch = project / "media-batches" / ("1" * 32)
    batch.mkdir(parents=True)
    for name in ("source-input.json", "analysis-config.json", "plan.json", "receipt.json"):
        (batch / name).touch()
    expected = [{"path": folder, "name": "frozen"}]
    assert picker.studio_project_locations(tmp_path, "artifacts")["histories"] == expected
    assert picker.studio_project_locations(tmp_path, folder)["histories"] == expected

    (project / "timeline.sqlite3").touch()
    assert picker.studio_project_locations(tmp_path, "artifacts")["histories"] == []
    assert picker.studio_project_locations(tmp_path, "artifacts")["projects"] == expected

    (project / "timeline.sqlite3").unlink()
    (batch / "receipt.json").unlink()
    assert picker.studio_project_locations(tmp_path, "artifacts")["histories"] == []


def test_create_empty_project_preserves_existing_batches_and_rejects_conflicts(tmp_path: Path):
    project = "artifacts/目录/空项目"
    path = tmp_path / project
    path.mkdir(parents=True)

    async def create_twice():
        return await asyncio.gather(
            picker.create_studio_project(tmp_path, {"project": project}),
            picker.create_studio_project(tmp_path, {"project": project}),
            return_exceptions=True,
        )

    results = asyncio.run(create_twice())
    assert {"project": project} in results
    errors = [error for error in results if isinstance(error, AppError)]
    assert len(errors) == 1
    assert errors[0].code in {"storage.project_exists", "storage.writer_busy"}
    assert picker.registered_creation_project(tmp_path, project) == path
    assert (path / "timeline.sqlite3").read_bytes().startswith(b"SQLite format 3\0")
    with pytest.raises(AppError, match="已有项目"):
        asyncio.run(picker.create_studio_project(tmp_path, {"project": project}))

    batch = tmp_path / "artifacts/frozen/media-batches" / ("a" * 32)
    batch.mkdir(parents=True)
    receipt = batch / "receipt.json"
    receipt.write_bytes(b"frozen batch")
    with pytest.raises(AppError, match="已有项目"):
        asyncio.run(picker.create_studio_project(tmp_path, {"project": "artifacts/frozen"}))
    assert receipt.read_bytes() == b"frozen batch"
    assert not ((tmp_path / "artifacts/frozen") / "timeline.sqlite3").exists()


def test_empty_project_initialization_failure_can_retry(tmp_path, monkeypatch):
    import sqlite3

    from gamingcreator.infrastructure import sqlite_store

    project = "artifacts/重试"
    root = tmp_path / project

    def fail_migration(connection):
        connection.execute("CREATE TABLE partial (id INTEGER)")
        raise sqlite3.OperationalError("injected migration failure")

    with monkeypatch.context() as patch:
        patch.setattr(sqlite_store, "migrate", fail_migration)
        with pytest.raises(AppError):
            asyncio.run(picker.create_studio_project(tmp_path, {"project": project}))

    assert not (root / "timeline.sqlite3").exists()
    assert not list(root.parent.glob(".studio-project-*"))
    assert asyncio.run(picker.create_studio_project(tmp_path, {"project": project})) == {
        "project": project
    }
