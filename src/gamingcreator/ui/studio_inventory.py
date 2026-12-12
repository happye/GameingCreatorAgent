"""Read-only inventory of the recordings selected in Studio."""

from pathlib import Path
from typing import Any, cast

from gamingcreator.application.source_inventory import build_source_inventory
from gamingcreator.application.storage import StoredRun
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.ffmpeg_signatures import FfmpegSignatureExtractor
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.studio_materials import removed_imports, removed_sources


def _stamp(path: Path) -> tuple[int, int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_ino, stat.st_size, stat.st_mtime_ns


async def project_inventory(
    project: Path, repository: Path, run_ids: list[str]
) -> dict[str, object]:
    hidden_runs = {run for _, run in removed_imports(project)}
    hidden_sources = removed_sources(project)
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        runs = [await store.load_run(run_id) for run_id in run_ids]
    finally:
        await store.close()
    if any(run.run_id in hidden_runs or run.asset.sha256 in hidden_sources for run in runs):
        raise AppError(
            "input.inventory", "选择中含有已移除的素材，请刷新后重新选择。", ExitCode.INPUT
        )
    assets = {f"source-{index:03d}": run for index, run in enumerate(runs, start=1)}
    paths = [run.asset.source_path for run in runs]
    before = {key: _stamp(run.asset.source_path) for key, run in assets.items()}
    report = await build_source_inventory(
        paths, FfmpegMediaProcessor(repository), FfmpegSignatureExtractor(repository)
    )
    return _project_report(report, assets, before)


def _project_report(
    report: dict[str, object],
    assets: dict[str, StoredRun],
    before: dict[str, tuple[int, int, int] | None],
) -> dict[str, object]:
    def rows(name: str) -> list[dict[str, Any]]:
        return cast(list[dict[str, Any]], report[name])

    def identify(item: dict[str, Any]) -> dict[str, Any]:
        run = assets[item["sourceId"]]
        return {
            **{key: value for key, value in item.items() if key not in {"sourceId", "path"}},
            "runId": run.run_id,
            "name": run.asset.source_path.name,
        }

    sources, failed = [], [identify(row) for row in rows("failedSources")]
    valid = set()
    for row in rows("sources"):
        key = row["sourceId"]
        asset = assets[key].asset
        if row["sha256"] != asset.sha256 or _stamp(asset.source_path) != before[key]:
            failed.append(identify({"sourceId": key, "message": "原片内容已变化，请重新导入。"}))
            continue
        sources.append(identify(row))
        valid.add(key)
    pairs = [
        {
            **{
                key: value
                for key, value in row.items()
                if key not in {"pathA", "pathB", "sourceA", "sourceB"}
            },
            "runA": assets[row["sourceA"]].run_id,
            "runB": assets[row["sourceB"]].run_id,
        }
        for row in rows("sharedFootageCandidates")
        if {row["sourceA"], row["sourceB"]} <= valid
    ]
    duplicates = [
        [assets[key].run_id for key in row["sourceIds"] if key in valid]
        for row in rows("duplicateGroups")
    ]
    return {
        "runIds": [run.run_id for run in assets.values()],
        "sources": sources,
        "shared": pairs,
        "duplicates": [group for group in duplicates if len(group) > 1],
        "notComparable": [
            identify(row) for row in rows("notComparable") if row["sourceId"] in valid
        ],
        "failed": failed,
    }
