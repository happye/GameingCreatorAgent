"""Directed gap repair keeps original billing and only calls the missing window."""

import asyncio
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import pytest
from test_analysis_reliability import Transport, failed_run, response
from test_analyze import RUN_ID, ScriptedAsr, asr_metadata, asr_result

from gamingcreator.application.analysis import resume_analysis
from gamingcreator.application.analysis_reliability import POLICY
from gamingcreator.application.inputs import PreparedAnalyze
from gamingcreator.application.media import SamplingParameters
from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004
from gamingcreator.application.providers import ProviderStatus
from gamingcreator.application.storage import RunStatus
from gamingcreator.domain.errors import AppError
from gamingcreator.infrastructure.deepseek_vision import DeepSeekVisionProvider
from gamingcreator.infrastructure.ffmpeg_media import write_manifest
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.ui import analysis_gap_repair as repair


def test_directed_repair_cannot_resume_through_full_analysis(tmp_path):
    async def scenario():
        bundle, project, source, store, transport, ports = await failed_run(tmp_path)
        try:
            parent = await store.load_run(RUN_ID)
            child = repair.repair_run_id(project, RUN_ID)
            assert child == repair.repair_run_id(tmp_path / "moved-project", RUN_ID)
            await store.create_run(
                child, bundle.asset, replace(parent.configuration, repair_source_run_id=RUN_ID)
            )
            with pytest.raises(AppError) as ordinary_resume:
                await resume_analysis(
                    PreparedAnalyze(source, project, None, None, child), store, project, ports
                )
            assert ordinary_resume.value.code == "input.repair_run"
            assert transport.calls == 2
        finally:
            await store.close()

    asyncio.run(scenario())


def test_directed_repair_uses_one_new_attempt_and_keeps_parent(tmp_path, monkeypatch):
    async def scenario():
        bundle, project, source, store, original_transport, ports = await failed_run(tmp_path)
        parent_resume = PreparedAnalyze(
            source, project, None, None, RUN_ID, window_failure_policy=POLICY
        )
        try:
            with pytest.raises(AppError) as covered:
                await resume_analysis(parent_resume, store, project, ports)
            assert covered.value.code == "analysis.coverage_gap"
            quote = await repair.get_repair_state(store, project, RUN_ID)
            assert quote["status"] == "ready"
            original = await store.load_timeline(RUN_ID, require_completed=False)
            assert quote["targets"][0]["stageId"] == "vision-000001"
            child = quote["repairRunId"]
        finally:
            await store.close()

        class FreshMedia:
            async def preprocess(self, video, output, params, context):
                assert params.max_frames == original.run.configuration.analysis.max_input_frames
                output.mkdir(parents=True)
                frames = []
                for frame in bundle.images:
                    target = output / frame.path.name
                    target.write_bytes(frame.path.read_bytes())
                    frames.append(
                        replace(
                            frame,
                            path=target,
                            evidence_id=frame.evidence_id.replace(RUN_ID, child, 1),
                        )
                    )
                target_bundle = replace(
                    bundle, images=tuple(frames), manifest_path=output / bundle.manifest_path.name
                )
                write_manifest(target_bundle, SamplingParameters(max_width=512, max_frames=100))
                return target_bundle

        local = ScriptedAsr(asr_result(ProviderStatus.NO_AUDIO))
        transport = Transport([response()])
        monkeypatch.setattr(repair, "FfmpegMediaProcessor", lambda _: FreshMedia())
        monkeypatch.setattr(
            repair,
            "LocalAsrProvider",
            lambda *_: SimpleNamespace(
                transcribe=local.transcribe, describe_request=lambda _: asr_metadata()
            ),
        )
        monkeypatch.setattr(repair, "admit_workspace_analysis", lambda *_: None)
        monkeypatch.setattr(
            "gamingcreator.infrastructure.analysis_runtime.pinned_asr_settings", lambda *_: None
        )
        monkeypatch.setattr(
            "gamingcreator.infrastructure.analysis_runtime.require_project_space", lambda *_: None
        )
        monkeypatch.setattr(
            "gamingcreator.infrastructure.analysis_runtime.vision_for_run",
            lambda recorder, ledger, _price, *, max_attempts: DeepSeekVisionProvider(
                transport,
                ledger,
                None,
                recorder,
                max_attempts=max_attempts,
                price_snapshot=DEEPSEEK_FLASH_20261004,
            ),
        )

        with pytest.raises(AppError):
            await repair.execute_gap_repair(
                project, tmp_path, RUN_ID, "0" * 64, Decimal(quote["maxCostCny"])
            )
        assert transport.calls == 0
        outcome = await repair.execute_gap_repair(
            project, tmp_path, RUN_ID, quote["quoteSha256"], Decimal(quote["maxCostCny"])
        )
        assert outcome.run_id == child and transport.calls == 1 and original_transport.calls == 3
        with pytest.raises(AppError):
            await repair.execute_gap_repair(
                project, tmp_path, RUN_ID, quote["quoteSha256"], Decimal(quote["maxCostCny"])
            )
        assert transport.calls == 1

        store = await SqliteTimelineStore.open(project, read_only=True)
        try:
            state = await repair.get_repair_state(store, project, RUN_ID)
            assert state["status"] == "completed"
            timeline = await store.load_completed_timeline(child)
            assert timeline.run.configuration.repair_source_run_id == RUN_ID
            assert timeline.run.status == RunStatus.COMPLETED
            assert {
                inv.stage_id for inv in timeline.invocations if inv.metadata.provider == "deepseek"
            } == {"vision-000001"}
            assert await store.window_reuse_sources(child) == ((RUN_ID, 2),)
            assert await store.load_timeline(RUN_ID, require_completed=False) == original
        finally:
            await store.close()

    asyncio.run(scenario())
