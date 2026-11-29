"""In-UI analysis resume: confirm, start, status, cancel, and the run lamp after success."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from urllib.parse import urlencode

from test_inspection_http import get, workspace
from test_material_tasks import seed_tasks
from test_material_tasks_http import unknown_attempt

from gamingcreator.application.analysis import AnalyzeOutcome
from gamingcreator.domain.errors import AppError, ExitCode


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
