"""Batch analysis validates every quote before sending and runs one item at a time."""

import asyncio
import threading
import time

import pytest
from test_material_tasks import seed_tasks

from gamingcreator.application.analysis import AnalyzeOutcome
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.ui.analysis_jobs import AnalysisJobs
from gamingcreator.ui.service import project_tasks_payload

PROJECT = "artifacts/project"


def batch_request(root, *caps):
    items = []
    for index, cap in enumerate(caps):
        run_id = f"run-{index:03}"
        page = asyncio.run(
            project_tasks_payload(root / PROJECT, run_id=run_id, limit=1, project_reference=PROJECT)
        )
        items.append(
            {
                "runId": run_id,
                "confirmedMaxCny": cap,
                "quoteSha256": page["tasks"][0]["batchQuoteSha256"],
            }
        )
    return {"project": PROJECT, "items": items, "consent": True}


def wait_for_terminal(service, batch_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        result = service.get_batch(PROJECT, batch_id)
        if result["status"] in {"finished", "failed", "cancelled"}:
            return result
        time.sleep(0.02)
    raise AssertionError("Batch did not reach a terminal state")


def test_confirmation_and_every_cap_are_checked_before_any_job(tmp_path, monkeypatch):
    seed_tasks(tmp_path / "artifacts", 2)
    seen = []

    async def analyze(*args, **kwargs):
        seen.append(args)
        raise AssertionError("invalid batch reached the provider")

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", analyze)
    service = AnalysisJobs(tmp_path)
    try:
        with pytest.raises(AppError):
            service.submit_batch({**batch_request(tmp_path, "5", "5"), "consent": False})
        with pytest.raises(AppError) as mismatch:
            service.submit_batch(batch_request(tmp_path, "5", "7"))
        assert mismatch.value.code == "analysis.cost_mismatch"
        assert mismatch.value.run_id == "run-001"
        with pytest.raises(AppError) as missing:
            service.get_batch_for_project(PROJECT)
        assert missing.value.code == "analysis.job_not_found"
        assert seen == []
    finally:
        service.close()


def test_batches_continue_to_the_next_confirmed_run_without_retry(tmp_path, monkeypatch):
    seed_tasks(tmp_path / "artifacts", 2)
    seen = []
    started = threading.Event()
    release = threading.Event()

    async def analyze(prepared, repository, *, allow_reanalysis=False):
        assert not allow_reanalysis
        seen.append(prepared.resume)
        if prepared.resume == "run-000":
            started.set()
            assert await asyncio.to_thread(release.wait, 5)
            raise AppError("provider.schema", "响应格式有误", ExitCode.PROVIDER, prepared.resume)
        return AnalyzeOutcome(prepared.resume, "media", 2, 0)

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", analyze)
    service = AnalysisJobs(tmp_path)
    try:
        accepted = service.submit_batch(batch_request(tmp_path, "5", "5"))
        assert started.wait(5)
        live = service.get_batch_for_project(PROJECT)
        assert live["batchId"] == accepted["batchId"]
        assert [row["status"] for row in live["items"]] == ["running", "queued"]
        assert seen == ["run-000"]
        with pytest.raises(AppError) as busy:
            service.submit_batch(batch_request(tmp_path, "5", "5"))
        assert busy.value.code == "storage.analysis_busy"
        release.set()
        completed = wait_for_terminal(service, accepted["batchId"])
        assert completed["status"] == "finished"
        first, second = completed["items"]
        assert (first["status"], first["error"]["code"]) == ("failed", "provider.schema")
        assert second["result"]["runId"] == "run-001"
        assert all(row["cost"]["remoteRequests"] == 0 for row in completed["items"])
        assert seen == ["run-000", "run-001"]
    finally:
        release.set()
        service.close()


def test_cancelling_a_batch_stops_the_active_job_and_skips_queued_items(tmp_path, monkeypatch):
    seed_tasks(tmp_path / "artifacts", 2)
    seen = []
    started = threading.Event()

    async def analyze(prepared, repository, *, allow_reanalysis=False):
        seen.append(prepared.resume)
        started.set()
        await asyncio.sleep(30)

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", analyze)
    service = AnalysisJobs(tmp_path)
    try:
        accepted = service.submit_batch(batch_request(tmp_path, "5", "5"))
        assert started.wait(5)
        cancellation = service.cancel_batch(PROJECT, accepted["batchId"])
        assert cancellation["cancellationRequested"] is True
        stopped = wait_for_terminal(service, accepted["batchId"])
        assert stopped["status"] == "cancelled"
        assert [item["status"] for item in stopped["items"]] == ["cancelled", "cancelled"]
        assert stopped["items"][1]["jobId"] is None
        assert seen == ["run-000"]
    finally:
        service.close()
