"""Fresh batches cannot treat missing evidence as permission to pay again."""

import asyncio
import base64
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from dataclasses import replace
from decimal import Decimal

import pytest
from test_analysis_batch_jobs import batch_request, wait_for_terminal
from test_analysis_jobs_http import _wait, post
from test_analysis_reliability import Transport, response, window_variant
from test_analyze import RUN_ID, ScriptedAsr, asr_metadata, asr_result
from test_analyze_v2 import CONFIG, WindowMedia, window_bundle
from test_inspection_http import get, workspace
from test_material_tasks import invocation, seed_tasks
from test_material_tasks_http import unknown_attempt

from gamingcreator.application.analysis import (
    AnalysisPorts,
    AnalyzeOutcome,
    prepare_media,
    run_new_analysis,
)
from gamingcreator.application.asr import LocalAsrSettings
from gamingcreator.application.budget import BudgetLedger
from gamingcreator.application.inputs import PreparedAnalyze
from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004
from gamingcreator.application.providers import ProviderStatus
from gamingcreator.application.storage import InvocationStatus, RunStatus
from gamingcreator.domain.errors import AppError
from gamingcreator.infrastructure import analysis_runtime
from gamingcreator.infrastructure.analysis_batch_files import receipt_paths
from gamingcreator.infrastructure.deepseek_vision import (
    DeepSeekVisionProvider,
    vision_prompt_fingerprint,
)
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.writer_lock import ProjectWriterLock
from gamingcreator.ui.analysis_jobs import AnalysisJobs
from gamingcreator.ui.service import project_tasks_payload

FULL, MIXED, FRESH = (letter * 32 for letter in "abc")


async def candidates(root, *, pending=False, partial=False):
    bundle, project, source = window_bundle(root)
    original = window_variant(bundle, project, RUN_ID)
    config = replace(
        CONFIG,
        vision_prompt_version="phase0-vision-v4",
        vision_prompt_hash=vision_prompt_fingerprint("phase0-vision-v4"),
    )
    transport = Transport([response()] * 3)
    prepared = PreparedAnalyze(source, project, config, Decimal(5), None)

    async def complete(store):
        cap = Decimal("2.016384") if partial else Decimal(5)
        ports = AnalysisPorts(
            WindowMedia(original),
            ScriptedAsr(asr_result(ProviderStatus.NO_AUDIO)),
            DeepSeekVisionProvider(
                transport,
                BudgetLedger(cap, 20, 100),
                None,
                store,
                price_snapshot=DEEPSEEK_FLASH_20261004,
            ),
            store,
            lambda request: asr_metadata(),
        )
        if partial:
            with pytest.raises(AppError) as error:
                await run_new_analysis(
                    replace(prepared, max_cost_cny=cap),
                    ports,
                    original.asset,
                    project,
                    run_id=RUN_ID,
                )
            assert error.value.code == "budget.exhausted" and transport.calls == 1
            return
        await run_new_analysis(prepared, ports, original.asset, project, run_id=RUN_ID)
        assert transport.calls == 3

    async def finish():
        store = await SqliteTimelineStore.open(project)
        try:
            await complete(store)
        finally:
            await store.close()

    store = await SqliteTimelineStore.open(project)
    try:
        if not pending:
            await complete(store)
        for run, changed in [(FULL, ()), (MIXED, (4,)), (FRESH, (4, 8))]:
            variant = window_variant(original, project, run, changed)
            await prepare_media(
                prepared,
                WindowMedia(variant),
                store,
                project,
                run_id=run,
                asset=variant.asset,
                max_image_width=512,
            )
        return [
            {
                "id": run,
                "sourceName": source.name,
                "sourceSha256": original.asset.sha256,
                "preparedPreview": True,
            }
            for run in (FULL, MIXED, FRESH)
        ], finish
    finally:
        await store.close()


def test_unsent_quote_excludes_paid_window_and_expires_on_unknown_attempt(tmp_path):
    asyncio.run(candidates(tmp_path, partial=True))
    url = f"/api/analyze-reuse?project=project&run={FULL}"
    with workspace(tmp_path) as base:
        data = json.loads(get(base, url)[2])
        report, offer = data["missing"], data["missingQuote"]
        assert [row["number"] for row in report["windows"]] == [2, 3]
        assert report["frameUses"] == 10 and offer["maxCostCny"] == "4.032768"
        assert offer["quoteSha256"] != report["evidenceSha256"]
        body = dict(
            project="project",
            runId=FULL,
            consent=True,
            missingQuoteSha256=offer["quoteSha256"],
            confirmedMaxCny=offer["maxCostCny"],
        )
        for change in (
            dict(consent=False),
            dict(confirmedMaxCny="5"),
            dict(missingQuoteSha256=report["evidenceSha256"]),
            dict(runId=MIXED),
        ):
            assert post(base, "/api/analyze-reuse", {**body, **change})[0] == 400

        owner = ProjectWriterLock(tmp_path / "project")
        owner.acquire()
        try:
            status, _, raw = post(base, "/api/analyze-reuse", body)
            job = json.loads(raw)
            assert status == 202 and job["mode"] == "missing"
            assert job["confirmedMaxCny"] == offer["maxCostCny"]
            failed = _wait(base, "project", job["jobId"])
            assert failed["error"]["code"] == "storage.writer_busy"
        finally:
            owner.close()

        unknown_attempt(tmp_path / "project", run_id=FRESH)
        refreshed = json.loads(get(base, url)[2])
        assert "missingQuote" not in refreshed and refreshed["missing"]["unknownAttempts"] == 1
        assert post(base, "/api/analyze-reuse", body)[0] == 400


def test_approved_missing_only_sends_unseen_windows(tmp_path, monkeypatch):
    asyncio.run(candidates(tmp_path, partial=True))
    calls = []

    async def send(self, payload, timeout_seconds):
        blocks = payload["messages"][1]["content"][1:]
        calls.append(
            [
                (
                    json.loads(frame["text"])["sourceUs"],
                    base64.b64decode(image["image_url"]["url"].split(",")[1]),
                )
                for frame, image in zip(blocks[::2], blocks[1::2], strict=True)
            ]
        )
        return response()

    # Keep the real worker and payload builder; no network, credentials or ASR install.
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(analysis_runtime.HttpxVisionTransport, "post", send)
    monkeypatch.setattr(
        analysis_runtime,
        "pinned_asr_settings",
        lambda root: LocalAsrSettings(root, "local", "a" * 40, ()),
    )
    url = f"/api/analyze-reuse?project=project&run={FULL}"
    with workspace(tmp_path) as base:
        offer = json.loads(get(base, url)[2])["missingQuote"]
        assert offer["maxCostCny"] == "4.032768"
        body = dict(
            project="project",
            runId=FULL,
            consent=True,
            missingQuoteSha256=offer["quoteSha256"],
            confirmedMaxCny=offer["maxCostCny"],
        )
        status, _, raw = post(base, "/api/analyze-reuse", body)
        job = json.loads(raw)
        assert status == 202 and job["mode"] == "missing"
        finished = _wait(base, "project", job["jobId"])
        assert finished["status"] == "finished", finished["error"]
        assert finished["result"]["eventCount"] == 3
        cost = finished["task"]["cost"]
        assert (cost["remoteRequests"], cost["remoteFrames"]) == (2, 10)
        assert cost["committedCny"] == "0.000052" and cost["unknownAttempts"] == 0
        assert post(base, "/api/analyze-reuse", body)[0] == 400

    # Windows overlap at one boundary frame. No image exclusive to window 1 is resent.
    media = tmp_path / "project" / "runs" / FULL / "media"
    assert calls == [
        [
            (i * 300_000, (media / f"frame-{i:06d}.jpg").read_bytes())
            for i in range(start, start + 5)
        ]
        for start in (4, 8)
    ]

    async def verify():
        store = await SqliteTimelineStore.open(tmp_path / "project", read_only=True)
        try:
            timeline = await store.load_completed_timeline(FULL)
            origin = await store.load_window_reuse(FULL, "vision-000000")
            assert origin.source_run_id == RUN_ID and origin.source_stage_id == "vision-000000"
            assert [call.stage_id for call in timeline.invocations if call.stage_id != "asr"] == [
                "vision-000001",
                "vision-000002",
            ]
        finally:
            await store.close()

    asyncio.run(verify())


def reviewed(root, *runs):
    items = []
    for run_id in runs:
        page = asyncio.run(
            project_tasks_payload(
                root / "project", run_id=run_id, limit=1, project_reference="project"
            )
        )
        items.append(
            {
                "runId": run_id,
                "quoteSha256": page["tasks"][0]["batchQuoteSha256"],
                "confirmedMaxCny": "5",
            }
        )
    return {"project": "project", "items": items, "consent": True}


def post_batch(base, body):
    return get(
        base,
        "/api/analyze-batch",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Origin": base},
        method="POST",
    )


@pytest.fixture
def no_analysis(monkeypatch):
    calls = []

    async def forbidden(*args, **kwargs):
        calls.append(args)
        raise AssertionError("no call allowed")

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", forbidden)
    yield
    assert not calls


def test_fresh_review_does_not_outlive_another_runs_analysis(tmp_path, no_analysis):
    _, finish = asyncio.run(candidates(tmp_path, pending=True))
    bodies = [reviewed(tmp_path, run) for run in (FULL, MIXED, FRESH)]
    asyncio.run(finish())
    assert bodies == [reviewed(tmp_path, run) for run in (FULL, MIXED, FRESH)]
    project = tmp_path / "project"
    before = (project / "timeline.sqlite3").read_bytes()
    with workspace(tmp_path) as base:
        for body, reason in zip(
            bodies, ["reuse_available", "reuse_available", "previous_analysis"], strict=True
        ):
            status, _, response_body = post_batch(base, body)
            assert status == 400 and json.loads(response_body)["code"] == "analysis.batch_" + reason
    assert not receipt_paths(project)
    assert before == (project / "timeline.sqlite3").read_bytes()


def test_new_origin_after_admission_blocks_queued_items_and_survives_restart(tmp_path, monkeypatch):
    _, finish = asyncio.run(candidates(tmp_path, pending=True))
    started, release = threading.Event(), threading.Event()
    calls = []

    async def hold(prepared, repository, **kwargs):
        calls.append(prepared.resume)
        started.set()
        assert await asyncio.to_thread(release.wait, 10)
        return AnalyzeOutcome(prepared.resume, "media", 2, 0)

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", hold)
    jobs = AnalysisJobs(tmp_path)
    try:
        batch = jobs.submit_batch(reviewed(tmp_path, FRESH, FULL, MIXED))
        assert started.wait(5)
        asyncio.run(finish())
        release.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            result = jobs.get_batch("project", batch["batchId"])
            if result["status"] == "finished":
                break
            time.sleep(0.02)
        assert [row["status"] for row in result["items"]] == ["finished", "failed", "failed"]
        for row, matched in zip(result["items"][1:], (3, 1), strict=True):
            assert row["error"]["code"] == "analysis.batch_reuse_available"
            assert f"{matched}/3" in row["error"]["message"]
    finally:
        release.set()
        jobs.close()
    reopened = AnalysisJobs(tmp_path)
    try:
        saved = reopened.get_batch("project", batch["batchId"])
        assert saved["restored"]
        assert [row["status"] for row in saved["items"]] == ["finished", "failed", "failed"]
        assert calls == [FRESH]
    finally:
        reopened.close()


@pytest.mark.parametrize("bad", [False, True], ids=["unsettled", "unreadable"])
def test_same_source_old_attempt_without_completed_window_blocks_fresh_batch(
    tmp_path, no_analysis, bad
):
    project, _ = seed_tasks(tmp_path / "artifacts", 2)
    body = batch_request(tmp_path, "5")
    unknown_attempt(project, run_id="run-001")
    if bad:
        with closing(sqlite3.connect(project / "timeline.sqlite3")) as db, db:
            db.execute("UPDATE provider_invocations SET metadata_json='{}' WHERE run_id='run-001'")
    assert body == batch_request(tmp_path, "5")
    before = (project / "timeline.sqlite3").read_bytes()
    expected = "history_unavailable" if bad else "previous_analysis"
    with workspace(tmp_path) as base:
        status, _, raw = post_batch(base, body)
        assert status == 400 and json.loads(raw)["code"] == "analysis.batch_" + expected
    assert not receipt_paths(project)
    assert before == (project / "timeline.sqlite3").read_bytes()


@pytest.mark.parametrize("mode", ["different-language", "paid-continuation"])
def test_preexisting_routes_still_use_original_task_checks(tmp_path, monkeypatch, mode):
    project, _ = seed_tasks(tmp_path / "artifacts", 1)

    async def record():
        store = await SqliteTimelineStore.open(project)
        try:
            target = await store.load_run("run-000")
            config = target.configuration
            if mode == "different-language":
                config = replace(config, analysis=replace(config.analysis, asr_language="en"))
            else:
                stage = "vision-000000"
                await store.begin_stage(target.run_id, stage, target.asset.sha256)
                metadata = invocation(
                    cost=Decimal("0.05"), price=config.analysis.price_version
                ).metadata
                await store.begin_invocation(
                    "paid",
                    target.run_id,
                    stage,
                    "logical",
                    invocation(price=config.analysis.price_version).metadata,
                )
                await store.finish_invocation(
                    "paid", InvocationStatus.FAILED, metadata, "provider.http"
                )
                await store.stop_run(target.run_id, RunStatus.FAILED, "provider.http")
            await store.create_run("other", target.asset, config)
        finally:
            await store.close()

    asyncio.run(record())
    unknown_attempt(project, run_id="other")
    calls = []

    async def offline(prepared, repository, *, allow_reanalysis):
        assert not allow_reanalysis and prepared.studio_snapshot_sha256
        calls.append(prepared.resume)
        return AnalyzeOutcome(prepared.resume, "media", 2, 0)

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", offline)
    jobs = AnalysisJobs(tmp_path)
    try:
        batch = jobs.submit_batch(batch_request(tmp_path, "5"))
        result = wait_for_terminal(jobs, batch["batchId"])
        assert result["status"] == "finished"
        assert calls == ["run-000"]
    finally:
        jobs.close()


async def extra_prepared(root, *run_ids):
    project = root / "project"
    store = await SqliteTimelineStore.open(project)
    labels = []
    try:
        saved = await store.load_run(FULL)
        bundle = await store.load_media_bundle(FULL)
        for run_id in run_ids:
            source = root / f"{run_id[-1]}.mp4"
            source.write_bytes(f"disposable source {run_id}".encode())
            sha = hashlib.sha256(source.read_bytes()).hexdigest()
            asset = replace(bundle.asset, source_path=source, media_id=sha, sha256=sha)
            variant = window_variant(
                replace(
                    bundle,
                    asset=asset,
                    images=tuple(
                        replace(image, evidence_id=f"{run_id}:{sha}:image:{index:06d}")
                        for index, image in enumerate(bundle.images)
                    ),
                ),
                project,
                run_id,
            )
            await prepare_media(
                PreparedAnalyze(source, project, saved.configuration.analysis, Decimal(5), None),
                WindowMedia(variant),
                store,
                project,
                run_id=run_id,
                asset=asset,
                max_image_width=512,
            )
            labels.append(
                {
                    "id": run_id,
                    "sourceName": source.name,
                    "sourceSha256": sha,
                    "preparedPreview": True,
                }
            )
    finally:
        await store.close()
    return labels


def missing_item(base, run_id=FULL):
    quote = json.loads(get(base, f"/api/analyze-reuse?project=project&run={run_id}")[2])
    offer = quote["missingQuote"]
    assert offer["maxCostCny"] == "4.032768"
    return {
        "runId": run_id,
        "confirmedMaxCny": offer["maxCostCny"],
        "missingQuoteSha256": offer["quoteSha256"],
    }


def status_batch(base, batch_id):
    status, _, raw = get(base, f"/api/analyze-batch?project=project&batch={batch_id}")
    assert status == 200, raw
    return json.loads(raw)


def wait_batch(base, batch_id):
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        batch = status_batch(base, batch_id)
        if batch["status"] in ("finished", "failed", "cancelled"):
            return batch
        time.sleep(0.02)
    raise AssertionError(batch)


_CRASH_BATCH = """
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / "tests"))
from test_analysis_reliability import response
from gamingcreator.application.asr import LocalAsrSettings
from gamingcreator.infrastructure import analysis_runtime
from gamingcreator.ui.analysis_jobs import AnalysisJobs

calls = 0
async def send(self, payload, timeout_seconds):
    global calls
    calls += 1
    if calls == 4:
        os._exit(17)
    return response()

analysis_runtime.HttpxVisionTransport.post = send
analysis_runtime.pinned_asr_settings = lambda root: LocalAsrSettings(root, "local", "a" * 40, ())
if len(sys.argv) > 3:
    AnalysisJobs._finish = lambda *args: os._exit(17)
AnalysisJobs(Path(sys.argv[1])).submit_batch(json.loads(sys.argv[2]))
time.sleep(10)
"""


def install_batch_transport(monkeypatch, *, reject_first=False):
    requests = []

    async def send(self, payload, timeout_seconds):
        blocks = payload["messages"][1]["content"][1:]
        requests.append(
            [
                (
                    json.loads(frame["text"])["sourceUs"],
                    base64.b64decode(image["image_url"]["url"].split(",")[1]),
                )
                for frame, image in zip(blocks[::2], blocks[1::2], strict=True)
            ]
        )
        if reject_first and len(requests) == 1:
            from gamingcreator.infrastructure.http_transport import HttpResponse

            return HttpResponse(400, b'{"error":{"type":"offline-fixture"}}')
        return response()

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(analysis_runtime.HttpxVisionTransport, "post", send)
    monkeypatch.setattr(
        analysis_runtime,
        "pinned_asr_settings",
        lambda root: LocalAsrSettings(root, "local", "a" * 40, ()),
    )
    return requests


@pytest.mark.parametrize("crash", [False, True], ids=["ordinary-mixed", "hard-restart"])
def test_batch_dispatches_only_approved_missing_windows_and_can_requote_unsent_tail(
    tmp_path, monkeypatch, crash
):
    asyncio.run(candidates(tmp_path, partial=True))
    finished, unknown, fresh = (tag * 32 for tag in "def")
    asyncio.run(extra_prepared(tmp_path, finished, unknown, fresh))
    project = tmp_path / "project"
    requests = install_batch_transport(monkeypatch, reject_first=not crash)
    with workspace(tmp_path) as base:
        missing = missing_item(base)
    original = reviewed(tmp_path, finished, unknown, fresh)["items"]
    body = {"project": "project", "consent": True}
    scoped = [missing, original[2]]
    parent_path = None
    if crash:
        # Completed predecessor commits. The next call leaves its reservation in SQLite,
        # then the isolated process exits before any response or dispatch of the tail.
        worker = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                _CRASH_BATCH,
                str(tmp_path),
                json.dumps(
                    {
                        **body,
                        "items": [*original[:2], *scoped],
                    }
                ),
            ],
            env={k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"},
            check=False,
            timeout=20,
        )
        assert worker.returncode == 17
        (parent_path,) = receipt_paths(project)
        parent_id = parent_path.stem[21:]
        parent_bytes = parent_path.read_bytes()
        body["resumesBatchId"] = parent_id
    with workspace(tmp_path) as base:
        if crash:
            before = (project / "timeline.sqlite3").read_bytes()
            reopened = status_batch(base, parent_id)
            assert reopened["status"] == "interrupted"
            assert [r["status"] for r in reopened["items"]] == [
                "finished",
                "unknown",
                "skipped",
                "skipped",
            ]
            assert [r["runId"] for r in reopened["items"] if r.get("canRequote")] == [FULL, fresh]
            assert reopened["items"][1]["cost"]["unknownAttempts"] == 1
            assert (project / "timeline.sqlite3").read_bytes() == before
            assert parent_path.read_bytes() == parent_bytes
            assert not requests
            # Fresh review cannot be used to replay an in-flight row or reorder the tail.
            scoped = [missing_item(base), reviewed(tmp_path, fresh)["items"][0]]
            assert post_batch(base, {**body, "items": scoped[::-1]})[0] == 400
            assert post_batch(base, {**body, "items": [original[1], *scoped]})[0] == 400
        else:
            scoped = [original[1], *scoped]
        assert (
            post_batch(
                base,
                {
                    **body,
                    "items": scoped,
                    "consent": False,
                },
            )[0]
            == 400
        )
        mixed_index = 0 if crash else 1
        an_invalid_cap = [*scoped]
        an_invalid_cap[mixed_index] = {**scoped[mixed_index], "confirmedMaxCny": "5"}
        assert post_batch(base, {**body, "items": an_invalid_cap})[0] == 400
        assert not requests
        expected_files = [parent_path] if crash else []
        assert receipt_paths(project) == expected_files
        status, _, raw = post_batch(base, {**body, "items": scoped})
        assert status == 202, raw
        accepted = json.loads(raw)
        assert accepted["schemaVersion"] == "analysis-batch-v2"
        assert accepted["resumesBatchId"] == (parent_id if crash else None)
        batch_id = accepted["batchId"]
        done = wait_batch(base, batch_id)
        mixed, fresh_row = done["items"][-2:]
        assert (mixed["mode"], mixed["confirmedMaxCny"], mixed["runMaxCostCny"]) == (
            "missing",
            "4.032768",
            "5",
        )
        assert mixed["status"] == fresh_row["status"] == "finished"
        assert mixed["cost"]["remoteRequests"] == 2 and mixed["cost"]["remoteFrames"] == 10
        assert mixed["cost"]["remainingCny"] == "4.999948"
        if not crash:
            assert done["items"][0]["status"] == "failed"
            assert done["items"][0]["cost"]["unknownAttempts"] == 1

    # Exact source-clock payloads for missing windows 2 and 3 only.
    media = project / "runs" / FULL / "media"
    assert requests[(0 if crash else 1) : (2 if crash else 3)] == [
        [
            (i * 300_000, (media / f"frame-{i:06d}.jpg").read_bytes())
            for i in range(start, start + 5)
        ]
        for start in (4, 8)
    ]
    assert len(requests) == (5 if crash else 6)
    if crash:
        assert parent_path.read_bytes() == parent_bytes
    else:
        assert (requests[0][0][0], requests[0][-1][0]) == (0, 1_200_000)
    old_count = len(requests)
    with workspace(tmp_path) as base:
        saved = status_batch(base, batch_id)
        assert saved["restored"] and saved["items"][-2]["cost"] == mixed["cost"]
        assert not any(row.get("canRequote") for row in saved["items"])
        if crash:
            assert status_batch(base, parent_id)["items"][1]["cost"]["unknownAttempts"] == 1
    assert len(requests) == old_count


def test_restart_recovers_committed_result_without_rewriting_interrupted_receipt(tmp_path):
    asyncio.run(candidates(tmp_path, partial=True))
    project = tmp_path / "project"
    with workspace(tmp_path) as base:
        body = {"project": "project", "items": [missing_item(base)], "consent": True}
    worker = subprocess.run(
        [sys.executable, "-B", "-c", _CRASH_BATCH, str(tmp_path), json.dumps(body), "after-commit"],
        env={k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"},
        check=False,
        timeout=20,
    )
    assert worker.returncode == 17
    (receipt,) = receipt_paths(project)
    db = project / "timeline.sqlite3"
    before = receipt.read_bytes(), db.read_bytes()
    raw = json.loads(before[0])["view"]
    assert raw["items"][0]["status"] == "running" and raw["items"][0]["result"] is None
    with workspace(tmp_path) as base:
        saved = status_batch(base, raw["batchId"])
        (row,) = saved["items"]
        assert saved["status"] == "interrupted" and row["status"] == "finished"
        assert row["recoveredResult"] and row["result"]["runId"] == FULL
        assert row["result"]["eventCount"] == 3 and not row.get("canRequote")
        assert row["cost"]["remoteRequests"] == 2
    assert before == (receipt.read_bytes(), db.read_bytes())
