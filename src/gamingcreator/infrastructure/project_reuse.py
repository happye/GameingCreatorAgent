"""Copy completed analysis into another Studio project without replaying provider calls."""

import hashlib
import json
import shutil
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile

from gamingcreator.application.analysis import planned_identity
from gamingcreator.application.analysis_reuse import stored_identity
from gamingcreator.application.inputs import AnalysisConfig
from gamingcreator.application.storage import RunStatus, StageStatus, StoredTimeline
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.models import EvidenceReference
from gamingcreator.infrastructure.local_paths import is_link
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore, _hash
from gamingcreator.infrastructure.studio_materials import removed_imports, removed_sources


def _projects(root: Path) -> Iterator[Path]:
    for folder in sorted(root.iterdir()):
        if is_link(folder) or not folder.is_dir():
            continue
        if (folder / "timeline.sqlite3").is_file():
            yield folder
        elif not folder.name.startswith("."):
            yield from _projects(folder)


async def find_completed(
    project: Path,
    digest: str,
    config: AnalysisConfig,
    *,
    root: Path | None = None,
    own: bool = False,
) -> tuple[StoredTimeline, dict[str, tuple[str, ...]]] | None:
    identity = planned_identity(config)
    for folder in (project,) if own else _projects(root or project.parent):
        db = folder / "timeline.sqlite3"
        if (
            (folder == project and not own)
            or is_link(folder)
            or not db.is_file()
            or is_link(db)
            or db.stat().st_nlink != 1
        ):
            continue
        try:
            if not own and digest in removed_sources(folder):
                continue
            hidden = {run for _, run in removed_imports(folder)}
            source = await SqliteTimelineStore.open(folder, read_only=True)
            try:
                for run_id in await source.completed_for_hash(digest):
                    if not own and run_id in hidden:
                        continue
                    run = await source.load_run(run_id)
                    if stored_identity(run.configuration) != identity:
                        continue
                    timeline = await source.load_completed_timeline(run_id)
                    if timeline.events and all(
                        not s.stage_id.startswith("policy-") for s in timeline.checkpoints
                    ):
                        return timeline, await source.vision_stage_event_ids(
                            run_id, in_response_order=True
                        )
            finally:
                await source.close()
        except (AppError, OSError):
            # Unreadable or removed material cannot authorize a match.
            continue
    return None


def isolated_copy(project: Path, video: Path, digest: str) -> Path:
    project.mkdir(exist_ok=True)
    folder = project / "recordings" / digest
    for part in (folder.parent, folder):
        if is_link(part):
            raise ValueError("录像目录不可为链接")
        part.mkdir(exist_ok=True)
        if part.resolve().parent != part.parent:
            raise ValueError("录像目录越界")
    dest = folder / video.name
    if is_link(dest):
        raise ValueError("录像不可为链接")
    if not dest.exists():
        with NamedTemporaryFile(dir=folder, delete=False) as f:
            tmp = Path(f.name)
        try:
            shutil.copyfile(video, tmp)
            if _hash(tmp) != digest:
                raise ValueError("复制时原片已改变")
            tmp.rename(dest)
        finally:
            tmp.unlink(missing_ok=True)
    if dest.stat().st_nlink != 1 or _hash(dest) != digest:
        raise ValueError("项目内录像与原片不符")
    return dest


async def reuse_input(
    project: Path,
    data: bytes,
    config: AnalysisConfig,
    *,
    root: Path,
    existing: dict[Path, str],
    budget: Decimal,
) -> bytes:
    if not project.parent.is_dir():
        return data
    document = json.loads(data)
    changed = False
    for item in document["items"]:
        video = Path(item["path"])
        if not video.is_absolute() or not video.is_file():
            continue
        digest = _hash(video)
        own = await find_completed(project, digest, config, own=True)
        if own:
            run = own[0].run
            item["path"] = str(run.asset.source_path)
            if run.configuration.analysis == config and run.configuration.max_cost_cny == budget:
                existing[run.asset.source_path] = run.run_id
            changed = True
        elif (project / "timeline.sqlite3").is_file() and await registered(project, digest):
            # A pending import already owns the immutable media row for this digest.
            continue
        elif await find_completed(project, digest, config, root=root):
            item["path"] = str(isolated_copy(project, video, digest))
            changed = True
    return json.dumps(document, ensure_ascii=False).encode() if changed else data


async def registered(project: Path, digest: str) -> bool:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        return await store.has_media(digest)
    finally:
        await store.close()


async def reuse_prepared(
    store: SqliteTimelineStore, run_id: str, *, root: Path | None = None
) -> bool:
    run = await store.load_run(run_id)
    digest = run.asset.sha256
    match = await find_completed(store.project, digest, run.configuration.analysis, own=True)
    if not match:
        match = await find_completed(store.project, digest, run.configuration.analysis, root=root)
    if match is None:
        return False
    source, stages = match
    target = await store.load_timeline(run_id, require_completed=False)

    def key(e: EvidenceReference) -> tuple[str, object, str, str]:
        return e.kind, e.source_time, e.sha256, e.transform_version

    local = {key(e): e.evidence_id for e in target.evidence}
    if (
        target.run.asset.origin_seconds != source.run.asset.origin_seconds
        or target.run.asset.duration_us != source.run.asset.duration_us
        or set(local) != {key(e) for e in source.evidence}
        or len(local) != len(target.evidence)
    ):
        raise AppError("storage.reuse", "原片时钟或采样帧有变化，无法沿用分析。", ExitCode.STORAGE)
    isolated_copy(store.project, run.asset.source_path, digest)
    links = {e.evidence_id: local[key(e)] for e in source.evidence}
    receipt = hashlib.sha256(json.dumps(sorted(links.items())).encode()).hexdigest()
    await store.import_completed(run_id, source, stages, links, receipt)
    return True


async def refresh_prepared(project: Path, root: Path) -> list[str]:
    """Import late results only for visible, never-sent local preparations."""
    read = await SqliteTimelineStore.open(project, read_only=True)
    pending = []
    try:
        hidden = {run_id for _, run_id in removed_imports(project)}
        removed = removed_sources(project)
        seen: dict[str, set[str]] = {}
        for run_id, status in await read.list_runs():
            if status != RunStatus.PENDING or run_id in hidden:
                continue
            run = await read.load_run(run_id)
            digest = run.asset.sha256
            if digest in removed or run.config_hash in seen.setdefault(digest, set()):
                continue
            checks = await read.load_checkpoints(run_id)
            if (
                len(checks) != 1
                or checks[0].stage_id != "media"
                or checks[0].status != StageStatus.COMPLETED
                or await read.load_invocations(run_id)
            ):
                continue
            config = run.configuration.analysis
            if await find_completed(project, digest, config, own=True):
                continue
            seen[digest].add(run.config_hash)
            if await find_completed(project, digest, config, root=root):
                pending.append(run_id)
    finally:
        await read.close()
    if not pending:
        return []
    store = await SqliteTimelineStore.open(project)
    try:
        return [run_id for run_id in pending if await reuse_prepared(store, run_id, root=root)]
    finally:
        await store.close()
