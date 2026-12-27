"""Content isolation uses real SQLite and real parsing with offline HTTP only."""

import asyncio
import hashlib
import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from test_analyze import RUN_ID, ScriptedAsr, asr_metadata, asr_result
from test_analyze_v2 import CONFIG, WindowMedia, window_bundle
from test_deepseek_vision import response_fixture
from test_inspection_http import get, workspace

from gamingcreator.application.analysis import (
    AnalysisPorts,
    prepare_media,
    resume_analysis,
    run_new_analysis,
    vision_windows,
)
from gamingcreator.application.analysis_recovery import isolated_resume_quote
from gamingcreator.application.analysis_reliability import POLICY, POLICY_STAGE, rejected_windows
from gamingcreator.application.budget import BudgetLedger
from gamingcreator.application.inputs import PreparedAnalyze
from gamingcreator.application.media import SamplingParameters
from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004
from gamingcreator.application.providers import CostStatus, ProviderStatus, ProviderUsage
from gamingcreator.application.storage import RunStatus
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.deepseek_vision import (
    DeepSeekVisionProvider,
    vision_prompt_fingerprint,
)
from gamingcreator.infrastructure.ffmpeg_media import write_manifest
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.window_segment_cache import WindowSegmentCache
from gamingcreator.ui.analysis_window_reuse import reuse_plan
from gamingcreator.ui.service import inspect_run


class Transport:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    async def post(self, payload, timeout_seconds):
        self.calls += 1
        return self.replies.pop(0)


@pytest.mark.parametrize(
    "resume,retry,policy,accepted",
    [
        (RUN_ID, False, POLICY, True),
        (None, False, POLICY, False),
        (RUN_ID, True, POLICY, False),
        (RUN_ID, False, "wrong", False),
    ],
)
def test_cli_policy_is_explicit_resume_only(tmp_path, resume, retry, policy, accepted):
    from gamingcreator.application.inputs import AnalyzeInput, prepare_analyze
    from gamingcreator.cli.main import _parser

    class Reader:
        def validate_video(self, path):
            return path

    command = AnalyzeInput(tmp_path / "source.mp4", tmp_path, None, None, resume, retry, policy)
    if accepted:
        prepared = prepare_analyze(command, Reader())
        assert prepared.window_failure_policy == POLICY
        parsed = _parser().parse_args(
            [
                "analyze",
                str(command.video),
                "--project",
                str(tmp_path),
                "--resume",
                RUN_ID,
                "--window-failure-policy",
                POLICY,
            ]
        )
        assert parsed.window_failure_policy == POLICY
    else:
        with pytest.raises(AppError) as refused:
            prepare_analyze(command, Reader())
        assert refused.value.code == "input.window_failure_policy"


def response(*, reject=False, usage=True, end=4, simultaneous=False, empty_facts=False):
    return response_fixture(
        events=[
            {
                "startFrameId": "f0",
                "endFrameId": "f0" if reject else f"f{end}",
                "observableFacts": [] if empty_facts else [fact],
                "mechanicTags": [],
                **({"evidenceIds": ["f0", f"f{end}"]} if empty_facts is not None else {}),
                "uncertainty": None,
            }
            for fact in (("角色移动", "镜头旋转") if simultaneous else ("角色移动",))
        ],
        usage={
            "prompt_tokens": 10,
            "completion_tokens": 4,
            "prompt_cache_hit_tokens": 0,
            "total_tokens": 14,
        }
        if usage
        else None,
    )


async def _check_mixed_preflight(root, store, target_id, project):
    from test_analysis_jobs_http import post
    from test_material_tasks import invocation

    from gamingcreator.application.storage import InvocationStatus

    url = f"/api/analyze-reuse?project=project&run={target_id}"
    db = project / "timeline.sqlite3"
    with workspace(root) as base:
        before = db.read_bytes()
        status, _, raw = get(base, url)
        assert status == 200
        response = json.loads(raw)
        assert not response["eligible"] and response["quoteSha256"] is None
        assert "missingQuote" not in response  # completed source, changed frame
        report = response["missing"]
        assert report["readOnly"] and report["matchedWindows"] == response["matchedWindows"] == 1
        assert report["unknownAttempts"] == 0 and report["frameUses"] == 10
        assert report["priceVersion"] == DEEPSEEK_FLASH_20261004.version
        assert report["onePassReservationCny"] == "4.032768"
        rows = report["windows"]
        assert [
            (row["number"], row["firstSampleUs"], row["lastSampleUs"], row["frames"])
            for row in rows
        ] == [(1, 0, 1_200_000, 5), (2, 1_200_000, 2_400_000, 5)]
        assert len({row["fingerprint"] for row in rows}) == 2
        assert json.loads(get(base, url)[2]) == response
        denied, _, error = post(
            base,
            "/api/analyze-reuse",
            {"project": "project", "runId": target_id, "quoteSha256": report["evidenceSha256"]},
        )
        assert denied == 400 and json.loads(error)["code"] == "analysis.reuse_unavailable"
        assert db.read_bytes() == before
        # A prior attempt with no successful windows is not an origin candidate.
        # It must nevertheless withhold the reference amount.
        source = await store.load_run(RUN_ID)
        old_id = "c" * 32
        await store.create_run(old_id, source.asset, source.configuration)
        await store.begin_stage(old_id, "vision-000001", source.asset.sha256)
        metadata = invocation().metadata
        await store.begin_invocation("unknown-1", old_id, "vision-000001", "logical-1", metadata)
        await store.finish_invocation(
            "unknown-1", InvocationStatus.INTERRUPTED, metadata, "provider.timeout"
        )
        await store.stop_run(old_id, RunStatus.INTERRUPTED, "provider.timeout")
        changed = db.read_bytes()
        uncertain = json.loads(get(base, url)[2])["missing"]
        assert uncertain["unknownAttempts"] == 1
        assert uncertain["onePassReservationCny"] is None
        assert uncertain["windows"] == rows
        assert uncertain["evidenceSha256"] != report["evidenceSha256"]
        assert db.read_bytes() == changed


def window_variant(bundle, project, run_id, changed=()):
    """Give each frame its own digest, then vary just the requested sample numbers."""
    media = project / "runs" / run_id / "media"
    media.mkdir(parents=True, exist_ok=True)
    frames = []
    for index, image in enumerate(bundle.images):
        data = image.path.read_bytes()
        if run_id == RUN_ID:
            data = data[:-2] + bytes([index]) + b"\xff\xd9"
        elif index in changed:
            data = data[:-3] + b"Z" + data[-2:]
        path = media / image.path.name
        path.write_bytes(data)
        frames.append(
            replace(
                image,
                path=path,
                sha256=hashlib.sha256(data).hexdigest(),
                evidence_id=image.evidence_id.replace(RUN_ID, run_id, 1),
            )
        )
    variant = replace(bundle, images=tuple(frames), manifest_path=media / "media-manifest.json")
    write_manifest(variant, SamplingParameters(max_width=512, max_frames=100))
    return variant


@pytest.mark.parametrize(
    "simultaneous,mixed",
    [(False, False), (True, False), (False, True)],
    ids=["ordinary", "same-start", "mixed-hit"],
)
def test_cross_run_reuse_binds_new_frame_ids_and_retains_verified_origin(
    tmp_path, simultaneous, mixed
):
    async def scenario():
        source_bundle, project, source = window_bundle(tmp_path)
        config = replace(
            CONFIG,
            vision_prompt_version="phase0-vision-v4",
            vision_prompt_hash=vision_prompt_fingerprint("phase0-vision-v4"),
        )
        target_id = "a" * 32
        source_bundle = window_variant(source_bundle, project, RUN_ID)
        # One shared frame invalidates two ordered windows.
        target_bundle = window_variant(source_bundle, project, target_id, (4,) if mixed else ())
        store = await SqliteTimelineStore.open(project)
        cache = WindowSegmentCache(project)
        source_transport, target_transport = (
            Transport([response(simultaneous=simultaneous)] * 3),
            Transport([]),
        )
        try:
            for run_id, bundle, transport in (
                (RUN_ID, source_bundle, source_transport),
                (target_id, target_bundle, target_transport),
            ):
                ports = AnalysisPorts(
                    WindowMedia(bundle),
                    ScriptedAsr(asr_result(ProviderStatus.NO_AUDIO)),
                    DeepSeekVisionProvider(
                        transport,
                        BudgetLedger(Decimal(5), 20, 100),
                        None,
                        store,
                        price_snapshot=DEEPSEEK_FLASH_20261004,
                    ),
                    store,
                    lambda request: asr_metadata(),
                    cache,
                )
                prepared = PreparedAnalyze(source, project, config, Decimal(5), None)
                if run_id == RUN_ID:
                    await run_new_analysis(prepared, ports, bundle.asset, project, run_id=run_id)
                else:
                    await prepare_media(
                        prepared,
                        ports.media,
                        store,
                        project,
                        run_id=run_id,
                        asset=bundle.asset,
                        max_image_width=512,
                    )
                    if mixed:
                        await _check_mixed_preflight(tmp_path, store, target_id, project)
                        assert source_transport.calls == 3 and target_transport.calls == 0
                        return
                    plan = await reuse_plan(store, project, target_id)
                    assert plan.quote_sha256 is not None and len(plan.origins) == 3
                    ordered = await store.vision_stage_event_ids(RUN_ID, in_response_order=True)
                    if simultaneous:
                        # Same start time, content-derived IDs. The prior chronological fallback
                        # silently reordered at least one pair, invalidating the stage digest.
                        assert ordered != await store.vision_stage_event_ids(RUN_ID)
                    for pointer in cache.root.glob("*.json"):
                        pointer.unlink()
                    saved_plan = await reuse_plan(store, project, target_id)
                    assert saved_plan.quote_sha256 == plan.quote_sha256
                    assert saved_plan.origins == plan.origins
                    with workspace(tmp_path) as base:
                        status, _, data = get(
                            base, f"/api/analyze-reuse?project=project&run={target_id}"
                        )
                    assert status == 200
                    quote = json.loads(data)
                    assert quote["eligible"] and quote["windows"] == quote["matchedWindows"] == 3
                    assert quote["quoteSha256"] == plan.quote_sha256
                    assert all(
                        saved_plan.origins[key].source_event_ids == ids
                        for key, ids in ordered.items()
                        if key.startswith("vision-")
                    )
                    local = replace(asr_metadata(), provider="faster-whisper-local")
                    ports = replace(
                        ports,
                        asr=ScriptedAsr(
                            replace(asr_result(ProviderStatus.NO_AUDIO), metadata=local)
                        ),
                        asr_metadata=lambda _, metadata=local: metadata,
                        segment_cache=None,
                        offline_origins=saved_plan.origins,
                    )
                    resume = PreparedAnalyze(source, project, None, None, run_id)
                    complete = store.complete_run

                    async def interrupted(_run_id):
                        raise AppError(
                            "storage.injected", "final commit interrupted", ExitCode.STORAGE
                        )

                    store.complete_run = interrupted
                    with pytest.raises(AppError, match="final commit interrupted"):
                        await resume_analysis(resume, store, project, ports)
                    store.complete_run = complete
                    retry = await reuse_plan(store, project, run_id)
                    assert retry.quote_sha256 and retry.quote_sha256 != saved_plan.quote_sha256
                    assert retry.origins == saved_plan.origins
                    await resume_analysis(
                        resume, store, project, replace(ports, offline_origins=retry.origins)
                    )
            assert source_transport.calls == 3 and target_transport.calls == 0
            target = await store.load_completed_timeline(target_id)
            assert len(target.events) == (6 if simultaneous else 3)
            assert all(event.event_id.startswith(target_id) for event in target.events)
            assert all(
                evidence.startswith(target_id)
                for event in target.events
                for evidence in event.evidence_ids
            )
            assert all(inv.metadata.provider != "deepseek" for inv in target.invocations)
            reuse = await store.load_window_reuse(target_id, "vision-000000")
            assert reuse is not None and reuse.source_run_id == RUN_ID
            assert not await rejected_windows(
                store, target.run, vision_windows(target_bundle, config)
            )
            view = await inspect_run(project, target_id, "", tmp_path)
            assert view["visionWindowReuse"] == [{"sourceRunId": RUN_ID, "windows": 3}]
            assert len(view["timeline"]) == len(target.events)
        finally:
            await store.close()

    asyncio.run(scenario())


async def failed_run(tmp_path, *, bad_reply=None, finish_crash=False, frames=5):
    bundle, project, source = window_bundle(tmp_path)
    images = []
    for index, image in enumerate(bundle.images):
        image.path.write_bytes(image.path.read_bytes()[:-2] + bytes([index]) + b"\xff\xd9")
        images.append(replace(image, sha256=hashlib.sha256(image.path.read_bytes()).hexdigest()))
    bundle = replace(bundle, images=tuple(images))
    write_manifest(bundle, SamplingParameters(max_width=512, max_frames=100))
    config = replace(
        CONFIG,
        vision_prompt_version="phase0-vision-v4",
        vision_prompt_hash=vision_prompt_fingerprint("phase0-vision-v4"),
        window_frames=frames,
    )
    store = await SqliteTimelineStore.open(project)
    transport = Transport(
        [
            response(end=frames - 1),
            bad_reply or response(reject=True, end=frames - 1),
            response(end=frames - 1),
        ]
    )
    provider = DeepSeekVisionProvider(
        transport,
        BudgetLedger(Decimal(5), 20, 100),
        None,
        store,
        price_snapshot=DEEPSEEK_FLASH_20261004,
    )
    ports = AnalysisPorts(
        WindowMedia(bundle),
        ScriptedAsr(asr_result(ProviderStatus.NO_AUDIO)),
        provider,
        store,
        lambda request: asr_metadata(),
    )
    original_complete = store.complete_run
    if finish_crash:
        from gamingcreator.domain.errors import ExitCode

        async def interrupted(run_id):
            raise AppError("storage.injected", "offline final commit crash", ExitCode.STORAGE)

        store.complete_run = interrupted
    with pytest.raises(AppError):
        await run_new_analysis(
            PreparedAnalyze(source, project, config, Decimal(5), None),
            ports,
            bundle.asset,
            project,
            run_id=RUN_ID,
        )
    store.complete_run = original_complete
    return bundle, project, source, store, transport, ports


def test_fresh_success_unknown_model_stops_before_next_send(tmp_path):
    from gamingcreator.infrastructure.http_transport import HttpResponse

    async def scenario():
        bundle, project, source, store, transport, ports = await failed_run(tmp_path, frames=3)
        body = json.loads(response(end=2).body)
        body["model"] = "future-model"
        transport.replies = [HttpResponse(200, json.dumps(body).encode()), response(end=2)]
        try:
            with pytest.raises(AppError) as stopped:
                await resume_analysis(
                    PreparedAnalyze(
                        source, project, None, None, RUN_ID, window_failure_policy=POLICY
                    ),
                    store,
                    project,
                    ports,
                )
            assert stopped.value.code == "analysis.isolation_ineligible"
            assert transport.calls == 3 and len(transport.replies) == 1
            rows = await store.load_checkpoints(RUN_ID)
            assert not any(
                row.stage_id == "vision-000002" and row.status.value == "completed" for row in rows
            )
            assert not any(row.stage_id == "vision-000003" for row in rows)
            attempts = await store.load_invocations(RUN_ID)
            latest = next(item for item in attempts if item.stage_id == "vision-000002")
            assert (
                latest.metadata.actual_model == "future-model"
                and latest.metadata.usage.cost_cny is None
            )
            assert (await store.load_run(RUN_ID)).status == RunStatus.FAILED
        finally:
            await store.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("point", ["before_commit", "after_commit"])
def test_policy_registration_crash_is_atomic_and_resumable(tmp_path, monkeypatch, point):
    from contextlib import contextmanager

    from gamingcreator.application.analysis_reliability import policy_hash
    from gamingcreator.domain.errors import ExitCode

    async def scenario():
        bundle, project, source, store, transport, ports = await failed_run(tmp_path)
        original = store._transaction

        @contextmanager
        def crashing():
            with original():
                yield
                if point == "before_commit":
                    raise AppError(
                        "storage.injected", "offline transaction crash", ExitCode.STORAGE
                    )
            if point == "after_commit":
                raise AppError("storage.injected", "offline postcommit crash", ExitCode.STORAGE)

        monkeypatch.setattr(store, "_transaction", crashing)
        try:
            with pytest.raises(AppError):
                await store.record_analysis_policy(
                    RUN_ID, policy_hash(await store.load_run(RUN_ID))
                )
            markers = [
                row for row in await store.load_checkpoints(RUN_ID) if row.stage_id == POLICY_STAGE
            ]
            assert len(markers) == (0 if point == "before_commit" else 1)
            assert all(row.status.value == "completed" for row in markers)
            monkeypatch.setattr(store, "_transaction", original)
            with pytest.raises(AppError) as gap:
                await resume_analysis(
                    PreparedAnalyze(
                        source, project, None, None, RUN_ID, window_failure_policy=POLICY
                    ),
                    store,
                    project,
                    ports,
                )
            assert gap.value.code == "analysis.coverage_gap" and transport.calls == 3
        finally:
            await store.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("change", ["unknown", "actual_model", "usage"])
def test_saved_completed_window_requires_settled_identity(tmp_path, monkeypatch, change):
    from gamingcreator.application.providers import ProviderUsage

    async def scenario():
        bundle, project, source, store, transport, ports = await failed_run(tmp_path)
        original = store.load_invocations

        async def altered(run_id):
            rows = []
            for row in await original(run_id):
                if row.stage_id == "vision-000000":
                    metadata = row.metadata
                    if change == "unknown":
                        metadata = replace(metadata, usage=ProviderUsage())
                    elif change == "actual_model":
                        metadata = replace(metadata, actual_model="future-model")
                    else:
                        metadata = replace(
                            metadata, usage=replace(metadata.usage, input_tokens=None)
                        )
                    row = replace(row, metadata=metadata)
                rows.append(row)
            return tuple(rows)

        monkeypatch.setattr(store, "load_invocations", altered)
        try:
            with pytest.raises(AppError) as stopped:
                await resume_analysis(
                    PreparedAnalyze(
                        source, project, None, None, RUN_ID, window_failure_policy=POLICY
                    ),
                    store,
                    project,
                    ports,
                )
            assert stopped.value.code == "analysis.isolation_ineligible" and transport.calls == 2
        finally:
            await store.close()

    asyncio.run(scenario())


def test_no_gap_can_complete_without_replaying_and_writer_lock_holds(tmp_path):
    async def scenario():
        bundle, project, source, store, transport, ports = await failed_run(
            tmp_path, bad_reply=response(), finish_crash=True
        )
        try:
            with pytest.raises(AppError):
                await SqliteTimelineStore.open(project)
            result = await resume_analysis(
                PreparedAnalyze(source, project, None, None, RUN_ID, window_failure_policy=POLICY),
                store,
                project,
                ports,
            )
            assert result.run_id == RUN_ID and transport.calls == 3
            assert (await store.load_completed_timeline(RUN_ID)).run.status == RunStatus.COMPLETED
            assert (project / "runs" / RUN_ID / "semantic_timeline.json").is_file()
        finally:
            await store.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("change", ["input_hash", "output_hash", "status"])
def test_policy_marker_tampering_refuses_resume(tmp_path, monkeypatch, change):
    async def scenario():
        bundle, project, source, store, transport, ports = await failed_run(tmp_path)
        selected = PreparedAnalyze(
            source, project, None, None, RUN_ID, window_failure_policy=POLICY
        )
        try:
            with pytest.raises(AppError):
                await resume_analysis(selected, store, project, ports)
            original = store.load_checkpoints

            async def corrupted(run_id):
                from gamingcreator.application.storage import StageStatus

                return tuple(
                    replace(
                        row, **{change: StageStatus.INTERRUPTED if change == "status" else "0" * 64}
                    )
                    if row.stage_id == POLICY_STAGE
                    else row
                    for row in await original(run_id)
                )

            monkeypatch.setattr(store, "load_checkpoints", corrupted)
            with pytest.raises(AppError) as refused:
                await resume_analysis(selected, store, project, ports)
            assert refused.value.code == "input.window_failure_policy" and transport.calls == 3
        finally:
            await store.close()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "corruption",
    [
        "actual_model",
        "request_id",
        "logical_request",
        "prompt",
        "usage",
        "unknown",
        "running",
        "uncommitted_success",
        "schema_usage",
        "schema_identity",
        "schema_object",
        "input_hash",
        "no_attempt",
    ],
)
def test_unsafe_saved_window_never_sends(tmp_path, monkeypatch, corruption):
    from gamingcreator.application.providers import CostStatus, ProviderUsage
    from gamingcreator.application.storage import InvocationStatus

    async def scenario():
        bundle, project, source, store, transport, ports = await failed_run(tmp_path)
        original = store.load_invocations
        original_checkpoints = store.load_checkpoints

        async def mutated(run_id):
            rows = await original(run_id)
            result = []
            for row in rows:
                if row.stage_id != "vision-000001":
                    result.append(row)
                    continue
                metadata = row.metadata
                if corruption == "no_attempt":
                    continue
                if corruption in ("actual_model", "request_id", "prompt"):
                    field = "prompt_version" if corruption == "prompt" else corruption
                    metadata = replace(
                        metadata, **{field: "wrong" if field != "request_id" else None}
                    )
                if corruption == "usage":
                    metadata = replace(metadata, usage=replace(metadata.usage, input_tokens=None))
                if corruption == "unknown":
                    metadata = replace(
                        metadata, usage=ProviderUsage(cost_status=CostStatus.UNVERIFIED)
                    )
                if corruption.startswith("schema_"):
                    details = json.loads(metadata.execution_details)
                    details["schemaError"] = {
                        "schema_usage": "usage_shape",
                        "schema_identity": "response_identity",
                        "schema_object": "object_type",
                    }[corruption]
                    metadata = replace(metadata, execution_details=json.dumps(details))
                row = replace(row, metadata=metadata)
                if corruption == "logical_request":
                    row = replace(
                        row,
                        logical_request_id=next(
                            item.logical_request_id
                            for item in rows
                            if item.stage_id == "vision-000000"
                        ),
                    )
                if corruption in ("running", "uncommitted_success"):
                    row = replace(
                        row,
                        status=InvocationStatus.RUNNING
                        if corruption == "running"
                        else InvocationStatus.COMPLETED,
                    )
                result.append(row)
            return tuple(result)

        async def checkpoints(run_id):
            return tuple(
                replace(row, input_hash="0" * 64)
                if corruption == "input_hash" and row.stage_id == "vision-000001"
                else row
                for row in await original_checkpoints(run_id)
            )

        monkeypatch.setattr(store, "load_invocations", mutated)
        monkeypatch.setattr(store, "load_checkpoints", checkpoints)
        try:
            with pytest.raises(AppError):
                await resume_analysis(
                    PreparedAnalyze(
                        source, project, None, None, RUN_ID, window_failure_policy=POLICY
                    ),
                    store,
                    project,
                    ports,
                )
            assert transport.calls == 2
        finally:
            await store.close()

    asyncio.run(scenario())


def test_ended_schema_crash_repaired_without_attempt_change(tmp_path):
    async def scenario():
        bundle, project, source, store, transport, ports = await failed_run(tmp_path)
        # Emulate a crash between durable finish_invocation and local finish_stage.
        await store._call(
            lambda: store._db.execute(
                "UPDATE stage_checkpoints SET status='interrupted',error_code='storage.interrupted' WHERE run_id=? AND stage_id='vision-000001'",
                (RUN_ID,),
            )
        )
        before = next(
            row for row in await store.load_checkpoints(RUN_ID) if row.stage_id == "vision-000001"
        )
        try:
            with pytest.raises(AppError) as gap:
                await resume_analysis(
                    PreparedAnalyze(
                        source, project, None, None, RUN_ID, window_failure_policy=POLICY
                    ),
                    store,
                    project,
                    ports,
                )
            assert gap.value.code == "analysis.coverage_gap" and transport.calls == 3
            after = next(
                row
                for row in await store.load_checkpoints(RUN_ID)
                if row.stage_id == "vision-000001"
            )
            assert (
                after.attempt == before.attempt
                and after.error_code == "provider.schema"
                and after.status.value == "failed"
            )
        finally:
            await store.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["budget", "auth", "storage"])
def test_next_hard_failure_stops_and_records_remaining_coverage(tmp_path, monkeypatch, failure):
    from gamingcreator.domain.errors import ExitCode
    from gamingcreator.infrastructure.http_transport import HttpResponse

    async def scenario():
        bundle, project, source, store, transport, ports = await failed_run(tmp_path)
        if failure == "budget":
            ports.vision._budget = BudgetLedger(Decimal("0.0000001"), 20, 100)
        elif failure == "auth":
            transport.replies = [HttpResponse(401, b"{}")]
        else:
            original = store.persist_timeline

            async def broken(run_id, stage_id, events, transcripts, output_hash, *, reuse=None):
                if stage_id == "vision-000002":
                    raise AppError("storage.injected", "offline injected", ExitCode.STORAGE)
                return await original(
                    run_id, stage_id, events, transcripts, output_hash, reuse=reuse
                )

            monkeypatch.setattr(store, "persist_timeline", broken)
        try:
            with pytest.raises(AppError) as stopped:
                await resume_analysis(
                    PreparedAnalyze(
                        source, project, None, None, RUN_ID, window_failure_policy=POLICY
                    ),
                    store,
                    project,
                    ports,
                )
            assert stopped.value.code.startswith(
                {"budget": "budget.", "auth": "provider.auth", "storage": "storage."}[failure]
            )
            coverage = json.loads(
                (project / "runs" / RUN_ID / "analysis_coverage.json").read_text()
            )
            assert [row["status"] for row in coverage["windows"]] == [
                "completed",
                "rejected",
                "unexecuted",
            ]
            assert not coverage["completedEligible"]
            assert (await store.load_run(RUN_ID)).status == RunStatus.FAILED
        finally:
            await store.close()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "version,empty_facts",
    [("v4", False), ("v4", True), ("v6", False), ("v6", None), ("v7", None)],
)
def test_isolation_keeps_fees_and_resumes_without_replays(tmp_path: Path, version, empty_facts):
    studio = version != "v4"

    class Media(WindowMedia):
        async def shot_edges(self, asset, timeout_seconds):
            return ()

    def tool_reply(mixed):
        rows = [{"frames": ["f1"], "content": "出现数字"}]
        if mixed:
            rows.append({"frames": ["f9"], "content": "未提供的帧"})
        envelope = response()
        data = json.loads(envelope.body)
        fn = {"name": "save_observations", "arguments": json.dumps({"observations": rows})}
        choice = data["choices"][0]
        choice["finish_reason"] = "tool_calls"
        choice["message"] = {
            "role": "assistant",
            "tool_calls": [{"type": "function", "function": fn}],
        }
        return replace(envelope, body=json.dumps(data).encode())

    async def scenario():
        bundle, project, source = window_bundle(tmp_path)
        images = []
        for index, image in enumerate(bundle.images):
            image.path.write_bytes(image.path.read_bytes()[:-2] + bytes([index]) + b"\xff\xd9")
            images.append(
                replace(image, sha256=hashlib.sha256(image.path.read_bytes()).hexdigest())
            )
        bundle = replace(bundle, images=tuple(images))
        write_manifest(bundle, SamplingParameters(max_width=512, max_frames=100))
        prompt = "phase0-vision-" + version
        config = replace(
            CONFIG,
            vision_prompt_version=prompt,
            vision_prompt_hash=vision_prompt_fingerprint(prompt),
        )
        store = await SqliteTimelineStore.open(project)
        transport = Transport(
            [tool_reply(False), tool_reply(True), tool_reply(False)]
            if version == "v7"
            else [
                response(),
                response(reject=empty_facts is False, empty_facts=empty_facts),
                response(),
            ]
        )
        provider = DeepSeekVisionProvider(
            transport,
            BudgetLedger(Decimal(5), 20, 100),
            None,
            store,
            price_snapshot=DEEPSEEK_FLASH_20261004,
        )
        local_asr = replace(
            asr_metadata(),
            usage=ProviderUsage(
                original_cost=Decimal(0),
                currency="CNY",
                cost_cny=Decimal(0),
                cost_status=CostStatus.CONFIRMED,
            ),
        )
        ports = AnalysisPorts(
            Media(bundle),
            ScriptedAsr(replace(asr_result(ProviderStatus.NO_AUDIO), metadata=local_asr)),
            provider,
            store,
            lambda request: local_asr,
        )
        try:
            with pytest.raises(AppError) as stopped:
                await run_new_analysis(
                    PreparedAnalyze(
                        source,
                        project,
                        config,
                        Decimal(5),
                        None,
                        studio_snapshot_sha256="a" * 64 if studio else None,
                    ),
                    ports,
                    bundle.asset,
                    project,
                    run_id=RUN_ID,
                )
            if studio:
                assert stopped.value.code == "analysis.coverage_gap"
                assert transport.calls == 3
                coverage = json.loads(
                    (project / "runs" / RUN_ID / "analysis_coverage.json").read_text()
                )
                assert [w["status"] for w in coverage["windows"]] == [
                    "completed",
                    "rejected",
                    "completed",
                ]
                assert not coverage["completedEligible"]
                if version == "v7":
                    view = await inspect_run(project, RUN_ID, "", tmp_path, partial=True)
                    assert view["partialCoverage"] == {"verifiedWindows": 2, "plannedWindows": 3}
                    assert len(view["timeline"]) == 3 and not view["completedEligible"]
                    replies = project / "runs" / RUN_ID / "observation-replies"
                    assert len(list(replies.glob("*.txt"))) == 1 and transport.calls == 3
                return
            assert stopped.value.code == "provider.schema"
            assert transport.calls == 2
            quote = await isolated_resume_quote(store, project, RUN_ID)
            assert quote["completedStageIds"] == ["vision-000000"]
            assert quote["rejectedStageIds"] == ["vision-000001"]
            assert quote["remainingStageIds"] == ["vision-000002"]
            assert quote["remainingFrames"] > 0
            assert quote == await isolated_resume_quote(store, project, RUN_ID)
            assert transport.calls == 2
            original = await store.load_run(RUN_ID)
            attempts = await store.load_invocations(RUN_ID)
            charged = [
                item.metadata.usage.cost_cny
                for item in attempts
                if item.stage_id.startswith("vision-")
            ]
            assert all(value is not None and value > 0 for value in charged)
            rejected = [item for item in attempts if item.error_code == "provider.schema"][0]
            details = json.loads(rejected.metadata.execution_details)
            projection = details["schemaProjection"]
            assert projection["events"][0]["startFrameId"] == "f0"
            assert projection["events"][0]["endFrameId"] == ("f4" if empty_facts else "f0")
            assert "角色移动" not in json.dumps(projection, ensure_ascii=False)
            assert len(json.dumps(projection).encode()) < 8192
            if empty_facts:
                assert details["schemaError"] == "event_facts"
            else:
                detail = details["schemaDetail"]
                assert detail["eventIndex"] == 0
                assert set(detail) == {"eventIndex", "startUs", "endUs"}
                assert detail["endUs"] == detail["startUs"] + 1
            selected = PreparedAnalyze(
                source, project, None, None, RUN_ID, window_failure_policy=POLICY
            )
            with pytest.raises(AppError) as gap:
                await resume_analysis(selected, store, project, ports)
            assert gap.value.code == "analysis.coverage_gap"
            assert transport.calls == 3
            coverage = json.loads(
                (project / "runs" / RUN_ID / "analysis_coverage.json").read_text()
            )
            assert [item["status"] for item in coverage["windows"]] == [
                "completed",
                "rejected",
                "completed",
            ]
            assert not coverage["completedEligible"]
            assert not (project / "runs" / RUN_ID / "semantic_timeline.json").exists()
            current = await store.load_run(RUN_ID)
            assert (
                current.config_hash == original.config_hash
                and current.configuration == original.configuration
            )
            assert current.status == RunStatus.FAILED
            partial = await inspect_run(project, RUN_ID, "", tmp_path, partial=True)
            assert partial["partialCoverage"] == {"verifiedWindows": 2, "plannedWindows": 3}
            assert partial["unverifiedWindows"] == [
                {"stageId": "vision-000001", "startUs": 1_200_000, "endUs": 2_400_001}
            ]
            assert partial["completedEligible"] is False and partial["searchEligible"] is False
            assert partial["timeline"] and transport.calls == 3
            with pytest.raises(AppError):
                await store.load_completed_timeline(RUN_ID)
            with pytest.raises(AppError) as gap:
                await resume_analysis(selected, store, project, ports)
            assert gap.value.code == "analysis.coverage_gap" and transport.calls == 3
            with pytest.raises(AppError) as ineligible:
                await isolated_resume_quote(store, project, RUN_ID)
            assert ineligible.value.code == "analysis.recovery_ineligible"
            assert (await store.load_invocations(RUN_ID))[: len(attempts)] == attempts
            with pytest.raises(AppError) as mismatch:
                await resume_analysis(
                    replace(selected, window_failure_policy="stop-v1"), store, project, ports
                )
            assert mismatch.value.code == "input.window_failure_policy"
            marker = next(
                row for row in await store.load_checkpoints(RUN_ID) if row.stage_id == POLICY_STAGE
            )
            assert marker.input_hash == marker.output_hash
        finally:
            await store.close()

    asyncio.run(scenario())
