"""A batch confirmation cannot be repurposed for other tasks or later terms."""

import asyncio
import json
import shutil
import sqlite3
import threading
from contextlib import closing
from copy import deepcopy
from urllib.parse import urlencode

from test_analysis_batch_jobs import PROJECT, batch_request, wait_for_terminal
from test_inspection_http import get, workspace
from test_material_tasks import seed_tasks

from gamingcreator.application.analysis import AnalyzeOutcome
from gamingcreator.infrastructure.analysis_batch_files import receipt_paths
from gamingcreator.ui.analysis_jobs import AnalysisJobs


def advance_same_price(project, run_id):
    with closing(sqlite3.connect(project / "timeline.sqlite3")) as db, db:
        cursor = db.execute(
            "UPDATE stage_checkpoints SET attempt=attempt+1 WHERE run_id=? AND stage_id='media'",
            (run_id,),
        )
        assert cursor.rowcount == 1


def test_local_batch_requires_the_reviewed_quote_for_every_item(tmp_path, monkeypatch):
    project, _ = seed_tasks(tmp_path / "artifacts", 2)
    clone = project.with_name("clone")
    shutil.copytree(project, clone)
    calls = []

    async def forbidden(*args, **kwargs):
        calls.append(args)
        raise AssertionError("invalid quote reached analysis")

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", forbidden)
    with workspace(tmp_path) as base:

        def read(run_id, reference=PROJECT):
            status, _, raw = get(
                base, "/api/tasks?" + urlencode({"project": reference, "run": run_id, "limit": 1})
            )
            assert status == 200
            return json.loads(raw)["tasks"][0]

        def reject(body, code):
            status, _, raw = get(
                base,
                "/api/analyze-batch",
                data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json", "Origin": base},
                method="POST",
            )
            assert status == 400 and json.loads(raw)["code"] == "analysis.batch_quote_" + code

        t1, t2 = [read(f"run-{i:03}") for i in range(2)]
        assert t1["sourceSha256"] == t2["sourceSha256"]
        quote = t2["batchQuoteSha256"]
        assert len(quote) == 64 and quote == read("run-001")["batchQuoteSha256"]
        assert quote != t1["batchQuoteSha256"]
        assert quote != read("run-001", "artifacts/clone")["batchQuoteSha256"]
        body = batch_request(tmp_path, "5", "5")
        reject({**body, "project": "artifacts/clone"}, "changed")
        for bad in (
            None,
            False,
            1,
            [],
            {},
            quote.upper(),
            "x" * 64,
            "a" * 63,
            "b" * 65,
            quote + "\n",
        ):
            changed = deepcopy(body)
            changed["items"][1]["quoteSha256"] = bad
            reject(changed, "invalid")
        old = deepcopy(body)
        del old["items"][1]["quoteSha256"]
        reject(old, "invalid")
        old["items"][1]["quoteSha256"] = t1["batchQuoteSha256"]
        reject(old, "changed")
        advance_same_price(project, "run-001")
        before = (project / "timeline.sqlite3").read_bytes()
        reject(body, "changed")
        updated = read("run-001")
        assert (
            updated["configuration"] == t2["configuration"]
            and updated["progress"] == t2["progress"]
        )
        assert updated["batchQuoteSha256"] != quote
        assert (project / "timeline.sqlite3").read_bytes() == before
    assert not calls and not receipt_paths(project) and not receipt_paths(clone)


def test_queued_item_is_not_sent_if_its_snapshot_changed_while_waiting(tmp_path, monkeypatch):
    project, _ = seed_tasks(tmp_path / "artifacts", 2)
    calls = []
    started, release = threading.Event(), threading.Event()

    async def blocked(prepared, repository, **kwargs):
        calls.append(prepared.resume)
        started.set()
        assert await asyncio.to_thread(release.wait, 5)
        return AnalyzeOutcome(prepared.resume, "media", 2, 0)

    monkeypatch.setattr("gamingcreator.ui.analysis_jobs.execute_analyze", blocked)
    jobs = AnalysisJobs(tmp_path)
    try:
        batch = jobs.submit_batch(batch_request(tmp_path, "5", "5"))
        assert started.wait(5)
        advance_same_price(project, "run-001")
        release.set()
        done = wait_for_terminal(jobs, batch["batchId"])
        assert [item["status"] for item in done["items"]] == ["finished", "failed"]
        assert done["items"][1]["error"]["code"] == "analysis.batch_quote_changed"
        assert calls == ["run-000"]
    finally:
        release.set()
        jobs.close()
