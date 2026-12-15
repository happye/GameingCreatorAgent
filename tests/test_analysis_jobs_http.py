"""In-UI analysis resume: confirm, start, status, cancel, and the run lamp after success."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
from decimal import Decimal
from urllib.parse import urlencode

from test_inspection_http import get, workspace
from test_material_tasks import seed_tasks
from test_material_tasks_http import unknown_attempt

from gamingcreator.application.analysis import AnalyzeOutcome
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.writer_lock import ProjectWriterLock


def post(base, path, value):
    return get(
        base,
        path,
        data=json.dumps(value).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )


def _body(project, run_id, cap="5", consent=True):
    return {"project": project, "runId": run_id, "confirmedMaxCny": cap, "consent": consent}


def test_gap_analysis_requires_same_origin_current_quote_and_one_job(tmp_path, monkeypatch):
    project, _ = seed_tasks(tmp_path / "artifacts", 1)
    parent, child = "c" * 32, "d" * 32
    reference, quote = "artifacts/project", "e" * 64
    started, release, completed = threading.Event(), threading.Event(), threading.Event()
    calls = []

    async def read(check_project, run_id, *, include_source=False):
        assert check_project == project.resolve() and run_id == parent
        return {
            "schemaVersion": "analysis-gap-repair-v1",
            "runId": parent,
            "sourceSha256": "a" * 64,
            "status": "completed" if completed.is_set() else "ready",
            "quoteSha256": None if completed.is_set() else quote,
            "repairRunId": child,
            "maxCostCny": "0.02",
        }, project / "source.mp4" if include_source else None

    async def execute(check_project, repository, run_id, fingerprint, confirmed):
        calls.append((check_project, repository, run_id, fingerprint, confirmed))
        started.set()
        assert await asyncio.to_thread(release.wait, 5)
        completed.set()
        return AnalyzeOutcome(child, "media", 2, 0)

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs._read_gap", read)
    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_gap_repair", execute)
    endpoint = "/api/analyze-gap"
    query = urlencode({"project": reference, "run": parent})
    body = {**_body(reference, parent, cap="0.02"), "quoteSha256": quote}
    with workspace(tmp_path) as base:
        assert json.loads(get(base, f"{endpoint}?{query}")[2])["status"] == "ready"
        assert post(base, endpoint, body)[0] == 403

        def confirm(value):
            return get(
                base,
                endpoint,
                data=json.dumps(value).encode(),
                method="POST",
                headers={"Content-Type": "application/json", "Origin": base},
            )

        assert confirm({**body, "consent": False})[0] == 400
        assert confirm({**body, "confirmedMaxCny": "0.01"})[0] == 400
        assert confirm({**body, "quoteSha256": "f" * 64})[0] == 400
        assert not calls
        try:
            assert confirm(body)[0] == 202
            assert started.wait(5)
            duplicate = json.loads(confirm(body)[2])
            assert duplicate["status"] == "running" and duplicate["quoteSha256"] is None
            assert json.loads(get(base, f"{endpoint}?{query}")[2])["status"] == "running"
        finally:
            release.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = json.loads(get(base, f"{endpoint}?{query}")[2])
            if state["status"] == "completed":
                break
            time.sleep(0.02)
        assert state["status"] == "completed" and state["repairRunId"] == child
        assert json.loads(confirm(body)[2])["status"] == "completed"
    assert calls == [(project.resolve(), tmp_path.resolve(), parent, quote, Decimal("0.02"))]


def test_gap_status_distinguishes_another_writer_from_interruption(tmp_path, monkeypatch):
    project, _ = seed_tasks(tmp_path / "artifacts", 1)
    parent, child = "c" * 32, "d" * 32

    async def read(check_project, run_id, *, include_source=False):
        assert check_project == project.resolve() and run_id == parent and not include_source
        return {
            "status": "running",
            "repairRunId": child,
            "task": {"cost": {"unknownAttempts": 1}},
        }, None

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs._read_gap", read)
    route = "/api/analyze-gap?" + urlencode({"project": "artifacts/project", "run": parent})
    owner = ProjectWriterLock(project)
    with workspace(tmp_path) as base:
        owner.acquire()
        try:
            assert json.loads(get(base, route)[2])["status"] == "running"
        finally:
            owner.close()
        interrupted = json.loads(get(base, route)[2])
    assert interrupted["status"] == "interrupted"
    assert interrupted["task"]["cost"]["unknownAttempts"] == 1


def _wait(base, project, job_id, timeout=8.0):
    deadline = time.monotonic() + timeout
    payload = {}
    while time.monotonic() < deadline:
        status, _, raw = get(base, "/api/analyze?" + urlencode({"project": project, "job": job_id}))
        payload = json.loads(raw)
        assert status == 200
        if payload["status"] in {"finished", "failed", "cancelled"}:
            return payload
        time.sleep(0.05)
    raise AssertionError(payload)


def test_read_and_unconfirmed_start_do_not_call_analyze(tmp_path, monkeypatch):
    project, _ = seed_tasks(tmp_path / "artifacts", 1)
    reference = "artifacts/project"
    calls = []

    async def forbidden(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("analysis started")

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", forbidden)
    with workspace(tmp_path) as base:
        listed, _, listed_raw = get(
            base, "/api/tasks?" + urlencode({"project": reference, "run": "run-000", "handoff": 1})
        )
        missing, _, missing_raw = get(
            base, "/api/analyze?" + urlencode({"project": reference, "run": "run-000"})
        )
        refused, _, refused_raw = post(
            base, "/api/analyze", _body(reference, "run-000", consent=False)
        )
        mismatch, _, mismatch_raw = post(
            base, "/api/analyze", _body(reference, "run-000", cap="5.0")
        )
        extra, _, _ = post(
            base, "/api/analyze", {**_body(reference, "run-000"), "video": "other.mp4"}
        )
    assert listed == 200 and json.loads(listed_raw)["tasks"][0]["nextAction"] == "analyze"
    assert missing == 404 and json.loads(missing_raw)["code"] == "analysis.job_not_found"
    assert refused == 400 and "还没有开始分析" in json.loads(refused_raw)["message"]
    assert mismatch == 400 and json.loads(mismatch_raw)["code"] == "analysis.cost_mismatch"
    assert extra == 400
    assert calls == []


def test_blocked_retry_is_explained_and_not_started(tmp_path, monkeypatch):
    project, _ = seed_tasks(tmp_path / "artifacts", 1)
    unknown_attempt(project)
    calls = []

    async def forbidden(*args, **kwargs):
        calls.append(args)
        raise AssertionError("blocked analysis started")

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", forbidden)
    with workspace(tmp_path) as base:
        status, _, raw = post(base, "/api/analyze", _body("artifacts/project", "run-000"))
    payload = json.loads(raw)
    assert status == 400 and payload["code"] == "analysis.not_ready"
    assert "费用未确认" in payload["message"]
    assert calls == []


def test_confirmed_start_status_and_green_run(tmp_path, monkeypatch):
    project, bundles = seed_tasks(tmp_path / "artifacts", 1)
    reference = "artifacts/project"
    seen = []

    async def finish(prepared, repository, *, allow_reanalysis=False):
        seen.append(prepared)
        assert allow_reanalysis is False
        assert prepared.resume == "run-000"
        assert prepared.config is None and prepared.max_cost_cny is None
        assert prepared.retry_uncertain is False
        assert prepared.video == bundles[0].asset.source_path
        assert prepared.project == project.resolve()
        with sqlite3.connect(project / "timeline.sqlite3") as database:
            database.execute(
                "UPDATE analysis_runs SET status='completed', error_code=NULL WHERE run_id=?",
                (prepared.resume,),
            )
        return AnalyzeOutcome(prepared.resume, "media-1", 4, 1)

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", finish)
    with workspace(tmp_path) as base:
        status, _, raw = post(base, "/api/analyze", _body(reference, "run-000"))
        accepted = json.loads(raw)
        assert status == 202 and accepted["schemaVersion"] == "analysis-job-v1"
        assert accepted["confirmedMaxCny"] == "5" and accepted["runId"] == "run-000"
        finished = _wait(base, reference, accepted["jobId"])
        runs_status, _, runs_raw = get(base, "/api/runs?" + urlencode({"project": reference}))
        again, _, again_raw = post(base, "/api/analyze", _body(reference, "run-000"))
    assert finished["status"] == "finished"
    assert finished["result"] == {
        "runId": "run-000",
        "status": "completed",
        "mediaId": "media-1",
        "eventCount": 4,
        "transcriptCount": 1,
    }
    assert finished["error"] is None
    run = json.loads(runs_raw)["runs"][0]
    assert runs_status == 200 and run["id"] == "run-000"
    assert run["completedEligible"] is True and run["preparedPreview"] is False
    assert again == 400 and json.loads(again_raw)["code"] == "analysis.already_complete"
    assert len(seen) == 1


def test_cancel_stops_the_running_analysis(tmp_path, monkeypatch):
    seed_tasks(tmp_path / "artifacts", 1)
    reference = "artifacts/project"
    started = asyncio.Event()

    async def slow(prepared, repository, *, allow_reanalysis=False):
        started.set()
        await asyncio.sleep(30)
        return AnalyzeOutcome(prepared.resume, "media", 0, 0)

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", slow)
    with workspace(tmp_path) as base:
        status, _, raw = post(base, "/api/analyze", _body(reference, "run-000"))
        accepted = json.loads(raw)
        assert status == 202
        deadline = time.monotonic() + 5
        while not started.is_set() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert started.is_set()
        cancel_status, _, cancel_raw = post(
            base, "/api/analyze-cancel", {"project": reference, "job": accepted["jobId"]}
        )
        finished = _wait(base, reference, accepted["jobId"])
    assert cancel_status == 200
    assert json.loads(cancel_raw)["cancellationRequested"] is True
    assert finished["status"] == "cancelled"
    assert finished["error"]["code"] == "operation.cancelled"
    assert "不会自动再跑" in finished["error"]["message"]


def test_coverage_gap_failure_is_visible(tmp_path, monkeypatch):
    seed_tasks(tmp_path / "artifacts", 1)

    async def gap(prepared, repository, *, allow_reanalysis=False):
        raise AppError(
            "analysis.coverage_gap",
            "后续窗口已保存；有拒绝缺口，整片仍未完成。",
            ExitCode.PROVIDER,
            prepared.resume,
        )

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", gap)
    with workspace(tmp_path) as base:
        status, _, raw = post(base, "/api/analyze", _body("artifacts/project", "run-000"))
        finished = _wait(base, "artifacts/project", json.loads(raw)["jobId"])
    assert status == 202
    assert finished["status"] == "failed"
    assert finished["result"] is None
    assert finished["error"]["code"] == "analysis.coverage_gap"
    assert "拒绝缺口" in finished["error"]["message"]


def test_second_live_job_in_one_project_is_refused(tmp_path, monkeypatch):
    seed_tasks(tmp_path / "artifacts", 1)
    started = asyncio.Event()

    async def slow(prepared, repository, *, allow_reanalysis=False):
        started.set()
        await asyncio.sleep(30)
        return AnalyzeOutcome(prepared.resume, "media", 0, 0)

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", slow)
    with workspace(tmp_path) as base:
        first, _, raw = post(base, "/api/analyze", _body("artifacts/project", "run-000"))
        deadline = time.monotonic() + 5
        while not started.is_set() and time.monotonic() < deadline:
            time.sleep(0.02)
        second, _, second_raw = post(base, "/api/analyze", _body("artifacts/project", "run-000"))
        post(
            base,
            "/api/analyze-cancel",
            {"project": "artifacts/project", "job": json.loads(raw)["jobId"]},
        )
    assert first == 202 and started.is_set()
    assert second == 409 and json.loads(second_raw)["code"] == "storage.analysis_busy"


def test_recovery_requires_current_quote_and_separate_confirmation(tmp_path, monkeypatch):
    project, _ = seed_tasks(tmp_path / "artifacts", 1)
    with sqlite3.connect(project / "timeline.sqlite3") as database:
        database.execute("UPDATE analysis_runs SET status='failed', error_code='provider.schema'")
    reference = "artifacts/project"
    quote_sha = "a" * 64
    calls = []

    async def quote(store, check_project, run_id):
        assert check_project == project.resolve() and run_id == "run-000"
        return {"quoteSha256": quote_sha, "maxCostCny": "5", "remainingWindows": 13}

    async def execute(prepared, repository, *, allow_reanalysis, recovery_quote_sha256):
        calls.append((prepared, recovery_quote_sha256))
        assert allow_reanalysis is False
        raise AppError("analysis.coverage_gap", "部分结果已保存", ExitCode.PROVIDER, "run-000")

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.isolated_resume_quote", quote)
    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", execute)
    with workspace(tmp_path) as base:
        status, _, raw = get(
            base, "/api/analyze-recovery?" + urlencode({"project": reference, "run": "run-000"})
        )
        assert status == 200 and json.loads(raw)["quoteSha256"] == quote_sha
        normal, _, normal_raw = post(base, "/api/analyze", _body(reference, "run-000"))
        assert normal == 400 and json.loads(normal_raw)["code"] == "analysis.recovery_required"
        body = {**_body(reference, "run-000"), "recoveryQuoteSha256": quote_sha}
        assert post(base, "/api/analyze", body)[0] == 403

        def confirm(value, path="/api/analyze"):
            return get(
                base,
                path,
                data=json.dumps(value).encode(),
                headers={"Content-Type": "application/json", "Origin": base},
                method="POST",
            )

        rejected_batch, _, batch_raw = confirm(
            {
                "project": reference,
                "items": [{"runId": "run-000", "confirmedMaxCny": "5", "quoteSha256": "f" * 64}],
                "consent": True,
            },
            "/api/analyze-batch",
        )
        assert (
            rejected_batch == 400 and json.loads(batch_raw)["code"] == "analysis.recovery_required"
        )
        assert confirm({**body, "consent": False})[0] == 400
        assert confirm({**body, "confirmedMaxCny": "6"})[0] == 400
        stale, _, stale_raw = confirm({**body, "recoveryQuoteSha256": "b" * 64})
        assert stale == 400 and json.loads(stale_raw)["code"] == "analysis.recovery_quote_changed"
        assert calls == []
        accepted, _, accepted_raw = confirm(body)
        assert accepted == 202
        job = _wait(base, reference, json.loads(accepted_raw)["jobId"])
    assert job["error"]["code"] == "analysis.coverage_gap"
    [(prepared, sent_quote)] = calls
    assert prepared.window_failure_policy == "isolate-schema-v1"
    assert prepared.retry_uncertain is False and sent_quote == quote_sha


def test_studio_start_rechecks_snapshot_after_getting_writer_lock(tmp_path, monkeypatch):
    import pytest

    from gamingcreator.cli.main import execute_analyze
    from gamingcreator.ui.analysis_jobs import _prepare

    project, _ = seed_tasks(tmp_path / "artifacts", 1)
    prepared = asyncio.run(_prepare(project, "run-000", "5"))
    assert prepared.studio_snapshot_sha256 is not None
    with sqlite3.connect(project / "timeline.sqlite3") as database:
        database.execute("UPDATE analysis_runs SET status='failed', error_code='provider.schema'")

    def forbidden(*args, **kwargs):
        pytest.fail("Provider was constructed for a stale Studio confirmation")

    monkeypatch.setattr("gamingcreator.infrastructure.analysis_runtime.vision_for_run", forbidden)
    with pytest.raises(AppError) as rejected:
        asyncio.run(execute_analyze(prepared, tmp_path))
    assert rejected.value.code == "analysis.start_snapshot_stale"


def test_studio_recovery_rechecks_confirmed_quote_in_worker(tmp_path, monkeypatch):
    from dataclasses import replace

    import pytest

    from gamingcreator.application.analysis_reliability import POLICY
    from gamingcreator.cli.main import execute_analyze
    from gamingcreator.ui.analysis_jobs import _prepare

    project, _ = seed_tasks(tmp_path / "artifacts", 1)
    ordinary = asyncio.run(_prepare(project, "run-000", "5"))
    prepared = replace(ordinary, window_failure_policy=POLICY, studio_snapshot_sha256=None)

    async def changed_quote(store, resolved_project, run_id):
        assert resolved_project == project.resolve() and run_id == "run-000"
        return {"quoteSha256": "b" * 64}

    def forbidden(*args, **kwargs):
        pytest.fail("Provider was constructed for a stale recovery quote")

    monkeypatch.setattr(
        "gamingcreator.infrastructure.analysis_runtime.isolated_resume_quote", changed_quote
    )
    monkeypatch.setattr("gamingcreator.infrastructure.analysis_runtime.vision_for_run", forbidden)
    with pytest.raises(AppError) as rejected:
        asyncio.run(execute_analyze(prepared, tmp_path, recovery_quote_sha256="a" * 64))
    assert rejected.value.code == "analysis.recovery_quote_stale"
