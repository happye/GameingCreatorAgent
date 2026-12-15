"""Malformed v1 snapshots fail closed even with a recomputed content digest."""

import asyncio
import json
import threading
from copy import deepcopy

import pytest
from test_analysis_batch_jobs import PROJECT, batch_request, wait_for_terminal
from test_analysis_batch_restart import interrupted_project
from test_inspection_http import get, workspace
from test_material_tasks import seed_tasks
from test_material_tasks_http import unknown_attempt

from gamingcreator.application.analysis import AnalyzeOutcome
from gamingcreator.application.analysis_reliability import digest
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.analysis_batch_files import receipt_paths
from gamingcreator.ui.analysis_jobs import AnalysisJobs


def packed(view):
    return json.dumps({"view": view, "sha256": digest(view)}, ensure_ascii=False).encode()


def malformed(clean):
    a, b, c, d = clean["items"]
    for index, changes in (
        (0, {"jobId": b["jobId"]}),
        (0, {"error": {**a["error"], "message": "private-detail"}}),
        (0, {"error": {**a["error"], "runId": d["runId"]}}),
        (0, {"error": {**a["error"], "exitCode": True}}),
        (0, {"identity": "not-a-hash"}),
        (1, {"result": {**b["result"], "runId": c["runId"]}}),
        (1, {"result": {**b["result"], "eventCount": False}}),
        (1, {"status": "cancelled"}),
        (2, {"result": b["result"]}),
        (2, {"jobId": None}),
        (2, {"confirmedMaxCny": "1E+999999999"}),
        (2, {"confirmedMaxCny": "NaN"}),
        (2, {"confirmedMaxCny": "0"}),
        (2, {"confirmedMaxCny": False}),
        (3, {"runId": a["runId"]}),
        (3, {"status": "skipped"}),
        (3, {"status": "running", "jobId": "1" * 32}),
        (3, {"restored": True}),
    ):
        view = deepcopy(clean)
        view["items"][index].update(changes)
        yield packed(view)
    for changes in (
        {"items": []},
        {"items": [d, b, c, a]},
        {"items": [a, c, b, d]},
        {"items": [{}] * 21},
        {"status": "finished"},
        {"externalActive": True},
        {"storageError": "private-detail"},
        {"cancellationRequested": 0},
        {"createdAt": "2025-04-01"},
    ):
        yield packed({**clean, **changes})
    for changes in (
        {"knownCny": "Infinity"},
        {"knownCny": "-1"},
        {"knownCny": "0_0"},
        {"knownCny": "1E+999999999"},
        {"remoteFrames": True},
        {"unknownAttempts": True},
        {"remoteRequests": -1},
        {"billingConfirmed": True},
        {"reservationRecordsComplete": False},
        {"remainingCny": "2.5"},
        {"committedCny": None},
        {"unknownReservationCny": "4"},
    ):
        view = deepcopy(clean)
        view["items"][0]["cost"].update(changes)
        yield packed(view)
    original = packed(clean)
    yield original.replace(b'"jobId":', b'"jobId": null, "jobId":', 1)
    yield original.replace(b'"jobId":', b'"jobId": NaN, "jobId":', 1)
    yield original.replace(b'"jobId":', b'"jobId": 1e999, "jobId":', 1)
    yield original.replace(b'"view":', b'"private-detail": 0, "view":', 1)
    yield original.decode().encode("utf-16")


def test_invalid_receipt_is_a_read_only_conflict_for_latest_and_id(tmp_path, monkeypatch):
    project = interrupted_project(tmp_path, "during")
    unknown_attempt(project, run_id="run-002")
    (receipt,) = receipt_paths(project)
    db = project / "timeline.sqlite3"
    before = db.read_bytes()
    clean = json.loads(receipt.read_bytes())["view"]
    url = f"/api/analyze-batch?project={PROJECT}"
    seen = []

    async def forbidden(*args, **kwargs):
        seen.append("sent")
        raise AssertionError("History initiated analysis")

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", forbidden)
    with workspace(tmp_path) as base:
        for raw in malformed(clean):
            receipt.write_bytes(raw)
            for endpoint in (url, url + "&batch=" + clean["batchId"]):
                status, _, body = get(base, endpoint)
                assert status == 409 and json.loads(body)["code"] == "storage.analysis_batch"
                assert b"private-detail" not in body
            assert receipt.read_bytes() == raw
        receipt.write_bytes(packed(clean))
        restored = json.loads(get(base, url)[2])
        assert restored["items"][2]["cost"]["unknownAttempts"] == 1
    assert db.read_bytes() == before and not seen


def test_budget_precision_legacy_unknown_reservations_and_live_cap_mismatch(tmp_path):
    project = interrupted_project(tmp_path, "during")
    (receipt,) = receipt_paths(project)
    view = json.loads(receipt.read_bytes())["view"]
    first, done, running, queued = view["items"]
    first["confirmedMaxCny"] = "5.00"
    first["cost"].update(
        unknownAttempts=1,
        remoteRequests=1,
        remoteFrames=None,
        reservationRecordsComplete=False,
        unknownReservationCny=None,
        committedCny=None,
        remainingCny=None,
    )
    done["cost"] = {
        **first["cost"],
        "remoteFrames": 2,
        "reservationRecordsComplete": True,
        "knownUnknownReservationCny": "0.25",
        "unknownReservationCny": "0.25",
        "committedCny": "0.25",
        "remainingCny": "4.75",
    }
    running["confirmedMaxCny"] = "7"
    queued["identity"] = "1" * 64
    unknown_attempt(project, run_id=first["runId"])
    history = AnalysisJobs(tmp_path)
    try:
        first["cost"]["remainingCny"] = "5"
        receipt.write_bytes(packed(view))
        with pytest.raises(AppError, match="批量分析记录"):
            history.get_batch_for_project(PROJECT)
        first["cost"]["remainingCny"] = None
        receipt.write_bytes(packed(view))
        restored = history.get_batch_for_project(PROJECT)["items"]
        assert restored[0]["cost"]["unknownAttempts"] == 1
        assert restored[1]["cost"]["unknownAttempts"] == 0  # Live ledger, not archived copy.
        for row in restored[2:]:
            assert row["unavailable"] and row["cost"] is None and row["result"] is None
        assert receipt.read_bytes() == packed(view)
    finally:
        history.close()


def test_finished_owner_also_checks_stored_receipt(tmp_path, monkeypatch):
    project, bundles = seed_tasks(tmp_path / "artifacts", 1)

    async def offline(prepared, repository, **kwargs):
        return AnalyzeOutcome(prepared.resume, bundles[0].asset.media_id, 1, 0)

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", offline)
    owner = AnalysisJobs(tmp_path)
    try:
        batch = owner.submit_batch(batch_request(tmp_path, "5"))
        wait_for_terminal(owner, batch["batchId"])
        (receipt,) = receipt_paths(project)
        view = json.loads(receipt.read_bytes())["view"]
        view["items"][0]["result"]["eventCount"] = -2
        receipt.write_bytes(packed(view))
        with pytest.raises(AppError, match="批量分析记录"):
            owner.get_batch_for_project(PROJECT)
    finally:
        owner.close()


@pytest.mark.parametrize("mode", ["shutdown", "item_cancel", "evict"])
def test_v1_reopens_after_cancellation_and_pre_worker_failure(tmp_path, monkeypatch, mode):
    project, bundles = seed_tasks(tmp_path / "artifacts", 2)
    entered = threading.Event()
    calls = []

    async def offline(prepared, repository, **kwargs):
        calls.append(prepared.resume)
        if prepared.resume == "run-000":
            entered.set()
            await asyncio.sleep(10)
        return AnalyzeOutcome(prepared.resume, bundles[1].asset.media_id, 1, 0)

    owner, reader = AnalysisJobs(tmp_path), AnalysisJobs(tmp_path)

    def no_space():
        raise AppError("storage.analysis_busy", "too many", ExitCode.STORAGE)

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", offline)
    if mode == "evict":
        monkeypatch.setattr(owner, "_evict", no_space)
    try:
        batch = owner.submit_batch(batch_request(tmp_path, "5", "5"))
        if mode != "evict":
            assert entered.wait(5)
            if mode == "shutdown":
                owner.close()
            else:
                job = owner.get_batch_for_project(PROJECT)["items"][0]["jobId"]
                owner.cancel(PROJECT, job)
        wait_for_terminal(owner, batch["batchId"])
        (receipt,) = receipt_paths(project)
        original = receipt.read_bytes()
        restored = reader.get_batch_for_project(PROJECT)
        assert restored["cancellationRequested"] == (mode == "shutdown")
        expected_status, items, expected_calls = {
            "shutdown": ("cancelled", ["cancelled", "skipped"], ["run-000"]),
            "item_cancel": ("finished", ["cancelled", "finished"], ["run-000", "run-001"]),
            "evict": ("failed", ["failed", "failed"], []),
        }[mode]
        assert restored["status"] == expected_status
        assert [row["status"] for row in restored["items"]] == items
        assert calls == expected_calls
        assert receipt.read_bytes() == original
    finally:
        owner.close()
        reader.close()
