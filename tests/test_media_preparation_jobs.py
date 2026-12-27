"""A live local worker owns preparation; saved state never claims another worker is alive."""

import asyncio
import contextlib
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

import pytest
from test_inspection_http import get, workspace
from test_media_batch import batch, task_snapshot  # noqa: F401 - pytest fixture

from gamingcreator.cli import main as cli
from gamingcreator.domain.errors import AppError
from gamingcreator.ui.media_preparation import (
    MediaPreparationJobs,
    _local_recording_reference,
    preparation_project,
)


@pytest.fixture
def preparation(request, monkeypatch):
    _, _, config, media, _ = request.getfixturevalue("batch")
    root = config.parent
    (root / "config.example.json").write_bytes(config.read_bytes())
    # Fake batch media is not a real container; metering still runs on submit.
    monkeypatch.setattr(
        "gamingcreator.ui.media_preparation.probe_duration_seconds",
        lambda repository, media_path: 1.0,
    )
    jobs = MediaPreparationJobs(root)
    document = {
        "project": "artifacts/准备项目",
        "paths": [str(path) for path in media.bundles],
        "profile": "frames",
        "maxCostCny": "1.25",
        "timeoutSeconds": 30,
    }
    try:
        yield jobs, document, media
    finally:
        jobs.close()


def wait_job(jobs, job, predicate=None):
    began = time.monotonic()
    while time.monotonic() - began < 10:
        value = jobs.get(job["project"], job["jobId"])
        if (
            predicate(value)
            if predicate
            else value["status"] in {"finished", "partial", "failed", "cancelled"}
            and not value["live"]
        ):
            return value
        time.sleep(0.01)
    raise AssertionError(value)


def hashes(root):
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file() and not path.name.endswith(("-wal", "-shm", ".lock"))
    }


def test_change_analysis_model_preserves_original_and_reopens_both_versions(preparation):
    jobs, document, _ = preparation
    detailed = "config.detailed-v6.example.json"
    (jobs.repository / detailed).write_bytes((Path(__file__).parents[1] / detailed).read_bytes())
    project = document["project"]
    first = wait_job(jobs, jobs.submit(dict(document, profile="detailed")))
    original = first["result"]["items"][0]
    request = dict(project=project, profile="qwen4-max", runIds=[original["runId"]])
    for change in ({"profile": "frames"}, {"runIds": []}, {"paths": document["paths"]}):
        with pytest.raises(AppError):
            jobs.select_model(request | change)
    selected = jobs.select_model(request)
    assert selected["model"] == "qwen4-max" and not selected["existing"]
    result = wait_job(jobs, selected["job"])["result"]
    assert result["modelInvocations"] == result["newReservations"] == 0
    other = result["items"][0]
    assert other["runId"] != original["runId"]
    assert other["sourceSha256"] == original["sourceSha256"]
    for profile, old, new in (("detailed", other, original), ("qwen4-max", original, other)):
        answer = jobs.select_model(dict(project=project, profile=profile, runIds=[old["runId"]]))
        assert answer["job"] is None
        assert answer["existing"] == {new["sourceSha256"]: new["runId"]}
    tasks = asyncio.run(task_snapshot(jobs.repository / project, [original, other]))
    assert {r.configuration.analysis.model for r, _, _ in tasks} == {"deepseek-flash", "qwen4-max"}
    assert all(str(r.configuration.max_cost_cny) == "1.25" and not calls for r, _, calls in tasks)


def test_three_prepared_tasks_live_progress_and_fresh_manager_reads_saved_history(
    preparation, capsys
):
    jobs, document, media = preparation
    job = jobs.submit(document)
    assert job["registeringNames"] == [path.name for path in media.bundles]
    done = wait_job(jobs, job)
    assert done["registeringNames"] == []
    assert done["status"] == "finished"
    assert "media-batch-progress-v1" not in capsys.readouterr().err
    assert done["progress"]["batchId"] == done["batchId"]
    assert [row["status"] for row in done["progress"]["items"]] == ["prepared"] * 3
    assert {row["sourceName"] for row in done["progress"]["items"]} == {
        path.name for path in media.bundles
    }
    result = done["result"]
    assert result["modelInvocations"] == result["newReservations"] == 0
    project = jobs.repository / document["project"]
    tasks = asyncio.run(task_snapshot(project, result["items"]))
    assert all(
        str(run.status) == "pending" and str(run.configuration.max_cost_cny) == "1.25" and not calls
        for run, _, calls in tasks
    )
    before = hashes(project)
    fresh = MediaPreparationJobs(jobs.repository)
    try:
        catalog = fresh.catalog(document["project"])
        assert catalog["activeJob"] is None
        assert len(catalog["batches"]) == 1
        assert catalog["batches"][0]["batchId"] == done["batchId"]
        with pytest.raises(AppError):
            fresh.get(document["project"], job["jobId"])
        assert hashes(project) == before
    finally:
        fresh.close()


def test_bad_item_continues_and_resume_reuses_original_completed_tasks(preparation):
    jobs, document, media = preparation
    bad = list(media.bundles)[1]
    media.bad.add(bad)
    original = wait_job(jobs, jobs.submit(document))
    assert original["status"] == "partial"
    assert [row["status"] for row in original["result"]["items"]] == [
        "prepared",
        "failed",
        "prepared",
    ]
    identities = [row["runId"] for row in original["result"]["items"]]
    extractions = list(media.extractions)
    media.bad.clear()
    resume = {"project": document["project"], "resume": original["batchId"], "timeoutSeconds": 30}
    completed = wait_job(jobs, jobs.submit(resume))
    assert completed["status"] == "finished"
    assert [row["runId"] for row in completed["result"]["items"]] == identities
    assert completed["result"]["reusedPreparedTasks"] == 2
    assert media.extractions == [*extractions, bad]


def test_stop_saves_current_item_and_resume_keeps_allocated_ids(preparation):
    jobs, document, media = preparation
    media.probe_delay = 0.3
    job = jobs.submit(document)
    ready = wait_job(
        jobs,
        job,
        lambda value: (
            value["progress"] is not None and value["progress"]["items"][0]["status"] == "prepared"
        ),
    )
    original_ids = [row["runId"] for row in ready["progress"]["items"]]
    requested = jobs.cancel(document["project"], job["jobId"])
    assert requested["cancellationRequested"]
    done = wait_job(jobs, job)
    assert done["status"] == "cancelled"
    assert done["result"]["exitCode"] == 130
    assert done["result"]["items"][0]["status"] == "prepared"
    media.probe_delay = 0
    result = wait_job(
        jobs,
        jobs.submit(
            {"project": document["project"], "resume": done["batchId"], "timeoutSeconds": 30}
        ),
    )
    assert [row["runId"] for row in result["result"]["items"]] == original_ids
    assert result["status"] == "finished"


def test_workspace_resumes_a_batch_frozen_before_its_database(preparation, request, monkeypatch):
    """TD013 through the workspace: resubmitting would orphan the frozen batch."""
    jobs, document, media = preparation
    _, input_path, config_path, _, _ = request.getfixturevalue("batch")
    project = jobs.repository / document["project"]
    original = cli.SqliteTimelineStore.open

    async def stopped(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli.SqliteTimelineStore, "open", stopped)
    with pytest.raises(KeyboardInterrupt):
        asyncio.run(
            cli.execute_prepare_media_batch(
                project,
                jobs.repository,
                input_path=input_path,
                config_path=config_path,
                max_cost_cny="1.25",
            )
        )
    monkeypatch.setattr(cli.SqliteTimelineStore, "open", original)
    assert not (project / "timeline.sqlite3").exists()
    batch_id = next((project / "media-batches").iterdir()).name
    with workspace(jobs.repository) as base:
        frozen = jobs.catalog(document["project"])["batches"][0]
        identity = {
            "project": document["project"],
            "batchId": batch_id,
            "runId": frozen["items"][0]["runId"],
            "removed": True,
        }
        assert post(base, "/api/studio/materials", identity, Origin=base)[0] == 400
        assert not (project / ".studio-removed-materials").exists()
    resume = {"project": document["project"], "resume": batch_id, "timeoutSeconds": 30}
    done = wait_job(jobs, jobs.submit(resume))
    assert done["status"] == "finished"
    assert [row["status"] for row in done["result"]["items"]] == ["prepared"] * 3
    (project / "media-batches" / ("f" * 32)).mkdir()
    (project / "timeline.sqlite3").rename(project / "lost.sqlite3")
    with pytest.raises(AppError, match="不能安全续跑"):
        jobs.submit(resume)


def test_one_worker_scope_guard_close_and_no_implicit_restart(preparation):
    jobs, document, media = preparation
    media.probe_delay = 0.3
    job = jobs.submit(document)
    wait_job(jobs, job, lambda value: value["progress"] is not None)
    with pytest.raises(AppError, match="已有批次"):
        jobs.submit(document)
    with pytest.raises(AppError):
        jobs.cancel("artifacts/其他项目", job["jobId"])
    assert jobs.catalog(document["project"])["activeJob"]["jobId"] == job["jobId"]
    jobs.close()
    stopped = jobs.get(document["project"], job["jobId"])
    assert stopped["status"] == "cancelled" and not stopped["live"]
    before = list(media.probes)
    fresh = MediaPreparationJobs(jobs.repository)
    try:
        assert fresh.catalog(document["project"])["activeJob"] is None
        assert media.probes == before
    finally:
        fresh.close()


@pytest.mark.parametrize(
    "changes",
    [
        {"project": "outside"},
        {"project": "artifacts"},
        {"project": "../outside"},
        {"paths": []},
        {"paths": ["same.mp4", "./same.mp4"]},
        {"paths": [None]},
        {"paths": ["https://remote.invalid/video.mp4"]},
        {"paths": ["\\\\remote\\share\\video.mp4"]},
        {"profile": "custom"},
        {"maxCostCny": "0"},
        {"maxCostCny": "NaN"},
        {"timeoutSeconds": True},
        {"timeoutSeconds": 86401},
        {"extra": True},
    ],
)
def test_invalid_request_creates_no_job_batch_or_staging_files(preparation, changes):
    jobs, document, media = preparation
    before = hashes(jobs.repository)
    with pytest.raises(AppError):
        jobs.submit({**document, **changes})
    assert hashes(jobs.repository) == before
    assert media.probes == media.extractions == []


@pytest.mark.parametrize(
    "nonlocal_path",
    [
        r"\\reject-only.invalid\share\recording.mp4",
        "//reject-only.invalid/share/recording.mp4",
        r"\/reject-only.invalid\share\recording.mp4",
        r"\\?\C:\reject-only\recording.mp4",
        r"\\?\UNC\reject-only.invalid\share\recording.mp4",
        r"\\.\reject-only\recording.mp4",
        r"\??\C:\reject-only\recording.mp4",
        r"\Device\reject-only\recording.mp4",
        "https://reject-only.invalid/recording.mp4",
    ],
)
def test_nonlocal_reference_is_rejected_before_resolution_or_metering(
    preparation, monkeypatch, nonlocal_path
):
    jobs, document, media = preparation
    before = hashes(jobs.repository)
    resolve = Path.resolve

    def guarded_resolve(path, *args, **kwargs):
        assert "reject-only" not in str(path), "nonlocal input reached path resolution"
        return resolve(path, *args, **kwargs)

    def unexpected_probe(*_):
        pytest.fail("any metering before validation of the whole batch is unsafe")

    monkeypatch.setattr(Path, "resolve", guarded_resolve)
    monkeypatch.setattr(
        "gamingcreator.ui.media_preparation.probe_duration_seconds", unexpected_probe
    )
    with pytest.raises(AppError, match="请使用本机录像路径"):
        jobs.submit({**document, "paths": [document["paths"][0], nonlocal_path]})
    assert hashes(jobs.repository) == before
    assert media.probes == media.extractions == []
    assert jobs.catalog(document["project"])["activeJob"] is None


@pytest.mark.parametrize(
    "local_path",
    [r"C:\素材\录像.mp4", "D:/footage/recording.mp4", "/Device/local/recording.mp4", "clips/a.mp4"],
)
def test_ordinary_local_path_syntax_is_not_rejected(local_path):
    assert _local_recording_reference(local_path)


def test_project_check_survives_concurrent_database_churn(tmp_path):
    """TD012: resolve() of a file being deleted may return a \\\\?\\ or $Deleted path."""
    project = tmp_path / "artifacts" / "准备项目"
    project.mkdir(parents=True)
    database = project / "timeline.sqlite3"
    stop = threading.Event()

    def churn():
        while not stop.is_set():
            with contextlib.suppress(OSError):
                database.write_bytes(b"x")
                database.unlink()

    worker = threading.Thread(target=churn)
    worker.start()
    try:
        began = time.monotonic()
        while time.monotonic() - began < 1:
            assert preparation_project(tmp_path, "artifacts/准备项目") == project.resolve()
    finally:
        stop.set()
        worker.join()


def test_linked_project_database_is_rejected(tmp_path):
    project = tmp_path / "artifacts" / "准备项目"
    project.mkdir(parents=True)
    outside = tmp_path / "outside.sqlite3"
    outside.write_bytes(b"")
    database = project / "timeline.sqlite3"
    try:
        database.symlink_to(outside)
    except OSError:
        if sys.platform != "win32":
            raise
        # Unprivileged Windows cannot create file symlinks; a junction is the
        # other reparse point that could redirect the database out of the project.
        import _winapi

        _winapi.CreateJunction(str(tmp_path), str(database))
    with pytest.raises(AppError, match="artifacts"):
        preparation_project(tmp_path, "artifacts/准备项目")


def test_hard_linked_project_database_is_rejected(tmp_path):
    project = tmp_path / "artifacts" / "准备项目"
    project.mkdir(parents=True)
    outside = tmp_path / "outside.sqlite3"
    outside.write_bytes(b"")
    os.link(outside, project / "timeline.sqlite3")
    with pytest.raises(AppError, match="artifacts"):
        preparation_project(tmp_path, "artifacts/准备项目")


def post(base, path, value, **headers):
    return get(
        base,
        path,
        data=json.dumps(value, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )


def test_http_submit_is_nonblocking_poll_and_explicit_cancel_scope(preparation):
    jobs, document, media = preparation
    media.probe_delay = 0.5
    with workspace(jobs.repository) as base:
        began = time.monotonic()
        status, _, raw = post(base, "/api/prepare-media-batch", document)
        assert status == 202 and time.monotonic() - began < 1
        job = json.loads(raw)
        query = urlencode({"project": document["project"], "job": job["jobId"]})
        assert get(base, "/api/media-preparation?" + query)[0] == 200
        scoped = post(
            base,
            "/api/cancel-media-preparation",
            {"project": "artifacts/other", "job": job["jobId"]},
        )
        assert scoped[0] == 404, scoped[2]
        assert post(base, "/api/prepare-media-batch", document)[0] == 409
        assert (
            post(
                base,
                "/api/cancel-media-preparation",
                {"project": document["project"], "job": job["jobId"]},
            )[0]
            == 200
        )
        end = time.monotonic() + 5
        while time.monotonic() < end:
            state = json.loads(get(base, "/api/media-preparation?" + query)[2])
            if not state["live"]:
                break
            time.sleep(0.01)
        assert state["status"] == "cancelled" and not state["live"]


def test_http_origin_and_exact_fields_rejected_without_writes(preparation):
    jobs, document, media = preparation
    before = hashes(jobs.repository)
    with workspace(jobs.repository) as base:
        assert (
            post(base, "/api/prepare-media-batch", document, Origin="https://outside.invalid")[0]
            == 403
        )
        assert post(base, "/api/prepare-media-batch", {**document, "resume": "a" * 32})[0] == 400
        assert (
            post(base, "/api/prepare-media-batch", {**document, "paths": ["file"] * 101})[0] == 400
        )
        assert (
            get(base, "/api/media-batches?" + urlencode({"project": document["project"]}))[0] == 200
        )
    assert hashes(jobs.repository) == before
    assert media.probes == []
