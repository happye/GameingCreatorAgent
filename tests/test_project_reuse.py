"""Exercise two separate stores, including media path and evidence isolation."""

import asyncio
from dataclasses import replace
from pathlib import Path

from test_sqlite_store import CONFIG, HASH, bundle_fixture, event_fixture

from gamingcreator.application.analysis import planned_identity
from gamingcreator.application.media import SamplingParameters
from gamingcreator.application.storage import StageStatus
from gamingcreator.infrastructure.ffmpeg_media import write_manifest
from gamingcreator.infrastructure.project_reuse import find_completed, isolated_copy, reuse_prepared
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore


def test_completed_copy_survives_source_removal_and_excludes_other_models(tmp_path):
    async def scenario():
        source = tmp_path / "project"
        target = tmp_path / "destination"
        identity = planned_identity(CONFIG.analysis)
        config = replace(
            CONFIG,
            pipeline_hash=identity["pipelineHash"],
            required_stages=tuple(identity["requiredStages"]),
        )
        bundle = bundle_fixture(tmp_path)
        store = await SqliteTimelineStore.open(source)
        try:
            await store.create_run("run-1", bundle.asset, config)
            await store.begin_stage("run-1", "media", HASH)
            await store.persist_media_bundle("run-1", bundle)
            await store.begin_stage("run-1", "asr", HASH)
            await store.finish_stage("run-1", "asr", StageStatus.COMPLETED, HASH)
            await store.begin_stage("run-1", "vision", HASH)
            await store.persist_timeline("run-1", "vision", (event_fixture(bundle),), (), HASH)
            await store.complete_run("run-1")
        finally:
            await store.close()

        sha = bundle.asset.sha256
        assert not await find_completed(target, sha, replace(config.analysis, model="different"))
        assert not await find_completed(target, "0" * 64, config.analysis)
        copied = isolated_copy(target, bundle.asset.source_path, sha)
        local = bundle_fixture(tmp_path, "run-2")
        (target / "runs").mkdir()
        (source / "runs" / "run-2").rename(target / "runs" / "run-2")
        directory = target / "runs" / "run-2" / "media"
        local = replace(
            local,
            asset=replace(local.asset, source_path=copied),
            manifest_path=directory / local.manifest_path.name,
            images=(replace(local.images[0], path=directory / local.images[0].path.name),),
        )
        write_manifest(local, SamplingParameters())
        dest = await SqliteTimelineStore.open(target)
        try:
            await dest.create_run("run-2", local.asset, config)
            await dest.begin_stage("run-2", "media", HASH)
            await dest.persist_media_bundle("run-2", local)
            await dest.finish_media_preparation("run-2")
            assert await reuse_prepared(dest, "run-2")
        finally:
            await dest.close()
        import json

        from gamingcreator.infrastructure.project_reuse import refresh_prepared, reuse_input
        from gamingcreator.infrastructure.studio_materials import set_source_removed

        set_source_removed(target, sha, True)
        existing: dict[Path, str] = {}
        data = json.dumps({"items": [{"path": str(bundle.asset.source_path)}]}).encode()
        selected = await reuse_input(
            target,
            data,
            config.analysis,
            root=tmp_path,
            existing=existing,
            budget=config.max_cost_cny,
        )
        assert json.loads(selected)["items"][0]["path"] == str(copied)
        assert existing == {copied: "run-2"}
        assert not await refresh_prepared(target, tmp_path)
        set_source_removed(target, sha, False)
        source.rename(tmp_path / "unavailable")
        bundle.asset.source_path.unlink()
        dest = await SqliteTimelineStore.open(target, read_only=True)
        try:
            result = await dest.load_completed_timeline("run-2")
            assert not result.invocations
            assert result.run.asset.source_path == copied
            assert result.events[0].observable_facts == event_fixture(bundle).observable_facts
            assert result.events[0].evidence_ids == (local.images[0].evidence_id,)
            assert all(e.artifact_path.is_relative_to(target) for e in result.evidence)
        finally:
            await dest.close()

    asyncio.run(scenario())
