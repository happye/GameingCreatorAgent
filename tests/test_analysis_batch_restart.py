"""Kill an isolated offline worker at receipt boundaries, then reopen the real project."""

import json
import os
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from test_analysis_batch_jobs import PROJECT, batch_request, wait_for_terminal
from test_analysis_batch_reuse import post_batch
from test_inspection_http import get, workspace
from test_material_tasks import seed_tasks
from test_material_tasks_http import unknown_attempt

from gamingcreator.application.analysis import AnalyzeOutcome
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.analysis_batch_files import BatchJournal, receipt_paths
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.ui.analysis_jobs import AnalysisJobs

_WORKER = """
import json, os, sys, time
from pathlib import Path
from gamingcreator.ui import analysis_jobs as jobs
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.application.analysis import AnalyzeOutcome

mode = sys.argv[2]
async def offline(prepared, repository, **kwargs):
    if prepared.resume == 'run-000':
        raise AppError('provider.schema', 'private-detail', ExitCode.PROVIDER, prepared.resume)
    if prepared.resume == 'run-001':
        return AnalyzeOutcome(prepared.resume, 'media', 3, 0)
    os._exit(17)

def after(project, run_id):
    if run_id == 'run-001':
        os._exit(17)

jobs.execute_analyze = offline
if mode == 'before':
    jobs.AnalysisJobs._process_batch = lambda self, batch: os._exit(17)
if mode == 'after':
    jobs._cost = after
service = jobs.AnalysisJobs(Path(sys.argv[1]))
service.submit_batch(json.loads(sys.argv[3]))
time.sleep(10)
"""


def interrupted_project(root, mode):
    project, _ = seed_tasks(root / "artifacts", 4)
    crash_worker(root, mode)
    return project


def crash_worker(root, mode):
    source = Path(__file__).resolve().parents[1] / "src"
    worker = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            _WORKER,
            str(root.resolve()),
            mode,
            json.dumps(batch_request(root, "5", "5", "5", "5")),
        ],
        env={**os.environ, "PYTHONPATH": str(source)},
        timeout=20,
        check=False,
    )
    assert worker.returncode == 17


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("before", ["skipped"] * 4),
        ("during", ["failed", "finished", "unknown", "skipped"]),
        ("after", ["failed", "finished", "skipped", "skipped"]),
    ],
)
def test_crash_reopen_is_read_only_and_preserves_send_uncertainty(tmp_path, mode, expected):
    project = interrupted_project(tmp_path, mode)
    if mode == "during":
        unknown_attempt(project, run_id="run-002")
    (receipt,) = receipt_paths(project)
    db = project / "timeline.sqlite3"
    before = db.read_bytes(), receipt.read_bytes()
    assert b"private-detail" not in before[1]
    with workspace(tmp_path) as base:
        url = f"/api/analyze-batch?project={PROJECT}"
        status, _, raw = get(base, url)
        assert status == 200
        batch = json.loads(raw)
        assert batch["restored"] and not batch["externalActive"]
        assert batch["status"] == "interrupted"
        assert [item["status"] for item in batch["items"]] == expected
        assert [item["runId"] for item in batch["items"]] == [f"run-{i:03}" for i in range(4)]
        assert json.loads(get(base, url + "&batch=" + batch["batchId"])[2]) == batch
        if mode == "during":
            failed, done, unknown, waiting = batch["items"]
            assert failed["error"]["code"] == "provider.schema"
            assert done["result"]["runId"] == "run-001"
            assert unknown["cost"]["unknownAttempts"] == 1
            assert unknown["cost"]["remoteRequests"] == 1
            assert waiting["jobId"] is None
    assert before == (db.read_bytes(), receipt.read_bytes())


def test_batch_history_cannot_cancel_another_owner_or_rebind_projects(tmp_path, monkeypatch):
    project, _ = seed_tasks(tmp_path / "artifacts", 2)
    other, _ = seed_tasks(tmp_path / "other", 2)
    entered, release = threading.Event(), threading.Event()
    calls = []

    async def offline(prepared, repository, **kwargs):
        calls.append(prepared.resume)
        entered.set()
        assert release.wait(5)
        return AnalyzeOutcome(prepared.resume, "media", 1, 0)

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", offline)
    owner, reader = AnalysisJobs(tmp_path), AnalysisJobs(tmp_path)
    try:
        first = owner.submit_batch(batch_request(tmp_path, "5", "5"))["batchId"]
        assert entered.wait(5)
        external = reader.get_batch_for_project(PROJECT)
        assert external["externalActive"]
        assert [row["status"] for row in external["items"]] == ["running", "queued"]
        with pytest.raises(AppError, match="另一个工作台"):
            reader.submit_batch(batch_request(tmp_path, "5"))
        with pytest.raises(AppError):
            reader.cancel_batch(PROJECT, first)
        assert calls == ["run-000"]
        release.set()
        wait_for_terminal(owner, first)
        second = reader.submit_batch(batch_request(tmp_path, "5"))["batchId"]
        wait_for_terminal(reader, second)
        assert owner.get_batch_for_project(PROJECT)["olderBatchId"] == first
        assert reader.get_batch(PROJECT, first)["newerBatchId"] == second
        unknown_attempt(project, run_id="run-001")
        assert owner.get_batch(PROJECT, first)["items"][1]["cost"]["unknownAttempts"] == 1
        original = SqliteTimelineStore._load_run

        def changed_run(store, run_id):
            run = original(store, run_id)
            return replace(run, asset=replace(run.asset, sha256="c" * 64))

        with monkeypatch.context() as patch:
            patch.setattr(SqliteTimelineStore, "_load_run", changed_run)
            for service in (owner, reader):
                changed = service.get_batch(PROJECT, first)["items"][0]
                assert changed["unavailable"] and not changed["result"] and not changed["cost"]
        latest, previous = receipt_paths(project)
        folder = other / latest.parent.name
        folder.mkdir()
        (folder / latest.name).write_bytes(latest.read_bytes())
        with pytest.raises(AppError, match="批量分析记录"):
            reader.get_batch_for_project("other/project")
        previous.write_bytes(previous.read_bytes().replace(b"finished", b"cancelled"))
        with pytest.raises(AppError, match="批量分析记录"):
            reader.get_batch(PROJECT, first)
    finally:
        release.set()
        owner.close()
        reader.close()


@pytest.mark.parametrize(
    ("failed_write", "expected"), [(1, []), (2, []), (3, ["run-000"]), (6, ["run-000", "run-001"])]
)
def test_storage_failure_stops_later_sends(tmp_path, monkeypatch, failed_write, expected):
    seed_tasks(tmp_path / "artifacts", 2)
    calls = []
    original = BatchJournal.save
    writes = 0

    def fail(self, view):
        nonlocal writes
        writes += 1
        if writes == failed_write:
            raise AppError("storage.analysis_batch", "写入失败", ExitCode.STORAGE)
        original(self, view)

    async def offline(prepared, repository, **kwargs):
        calls.append(prepared.resume)
        return AnalyzeOutcome(prepared.resume, "media", 1, 0)

    monkeypatch.setattr(BatchJournal, "save", fail)
    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", offline)
    owner = AnalysisJobs(tmp_path)
    try:
        if failed_write == 1:
            with pytest.raises(AppError, match="写入失败"):
                owner.submit_batch(batch_request(tmp_path, "5", "5"))
        else:
            accepted = owner.submit_batch(batch_request(tmp_path, "5", "5"))
            stopped = wait_for_terminal(owner, accepted["batchId"])
            message = "最新结果未保存" if failed_write == 6 else "已停止后续发送"
            assert message in stopped["storageError"]
        assert calls == expected
    finally:
        owner.close()


def test_dispatched_child_prevents_replay_from_ancestor_even_without_sqlite_attempt(tmp_path):
    project = interrupted_project(tmp_path, "before")
    (receipt,) = receipt_paths(project)
    full = batch_request(tmp_path, "5", "5", "5", "5")
    parent = receipt.stem[21:]
    parent_before = receipt.read_bytes()
    original = {**full, "items": full["items"][:2], "resumesBatchId": parent}
    source = Path(__file__).resolve().parents[1] / "src"
    worker = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            _WORKER.replace(
                "service = jobs.AnalysisJobs",
                "jobs.AnalysisJobs._run = lambda *a, **kw: os._exit(27)\nservice = jobs.AnalysisJobs",
            ),
            str(tmp_path),
            "during",
            json.dumps(original),
        ],
        env={**os.environ, "PYTHONPATH": str(source)},
        timeout=20,
        check=False,
    )
    assert worker.returncode == 27
    child_file, unchanged = receipt_paths(project)
    assert unchanged.read_bytes() == parent_before
    child = child_file.stem[21:]
    db = project / "timeline.sqlite3"
    before_db = db.read_bytes()
    with workspace(tmp_path) as base:

        def read(identifier):
            status, _, raw = get(base, f"/api/analyze-batch?project={PROJECT}&batch={identifier}")
            assert status == 200
            return json.loads(raw)["items"]

        dispatched, waiting = read(child)
        assert dispatched["status"] == "unknown" and dispatched["jobId"]
        assert dispatched["cost"]["remoteRequests"] == 0
        assert not dispatched.get("canRequote") and waiting["canRequote"]
        still_parent = read(parent)
        assert all(row["continuedBatchId"] == child for row in still_parent[:2])
        assert not any(row.get("canRequote") for row in still_parent[:2])
        assert all(row["canRequote"] for row in still_parent[2:])
        for body in (original, {**original, "items": original["items"][:1]}):
            code, _, data = post_batch(base, body)
            assert code == 400 and json.loads(data)["code"] == "analysis.batch_resume_invalid"
    assert receipt_paths(project) == [child_file, unchanged]
    assert receipt.read_bytes() == parent_before and db.read_bytes() == before_db
