"""Removal during a local preparation keeps its identity through reload and completion."""

import asyncio
import json
import threading
from urllib.parse import urlencode

import pytest
from test_inspection_http import get, workspace
from test_media_batch import batch  # noqa: F401
from test_media_preparation_jobs import post, preparation, wait_job  # noqa: F401


def _read(base, endpoint, project):
    status, _, raw = get(base, endpoint + "?" + urlencode({"project": project}))
    assert status == 200, raw
    return json.loads(raw)


def test_import_visibility_is_scoped_to_one_frozen_item(preparation):  # noqa: F811
    jobs, document, media = preparation
    first = wait_job(jobs, jobs.submit(document))
    original = first["progress"]["items"][0]
    second = wait_job(jobs, jobs.submit({**document, "paths": document["paths"][:1]}))
    duplicate = second["progress"]["items"][0]
    assert duplicate["sourceSha256"] == original["sourceSha256"]
    assert duplicate["runId"] != original["runId"]
    project = document["project"]
    folder = jobs.repository / project
    db = folder / "timeline.sqlite3"
    saved = folder / "media-batches" / second["batchId"] / "state.json"
    before = db.read_bytes(), saved.read_bytes()
    path = "/api/studio/materials"
    body = {
        "project": project,
        "batchId": second["batchId"],
        "runId": duplicate["runId"],
        "removed": True,
    }
    with workspace(jobs.repository) as base:
        assert post(base, path, body)[0] == 403
        for bad in [
            {"runId": original["runId"]},
            {"batchId": "../outside"},
            {"project": "artifacts/other"},
            {"sourceSha256": original["sourceSha256"]},
            {"removed": 1},
        ]:
            assert post(base, path, {**body, **bad}, Origin=base)[0] == 400
        assert not (folder / ".studio-removed-materials").exists()
        assert post(base, path, body, Origin=base)[0] == 200
        assert post(base, path, body, Origin=base)[0] == 200
    with workspace(jobs.repository) as base:
        catalog = _read(base, "/api/runs", project)
        rows = {row["id"]: row for row in catalog["runs"]}
        assert not rows[original["runId"]].get("removed")
        assert rows[duplicate["runId"]]["removedImport"] == second["batchId"]
        assert (
            catalog["removedImports"]
            == _read(base, "/api/media-batches", project)["removedImports"]
        )
        assert post(base, path, {**body, "removed": False}, Origin=base)[0] == 200
        assert all(not row.get("removed") for row in _read(base, "/api/runs", project)["runs"])
    assert before == (db.read_bytes(), saved.read_bytes())
    assert len(media.extractions) == 4


@pytest.mark.browser
def test_pending_removal_reload_restore_and_completion(preparation, monkeypatch):  # noqa: F811
    pw = pytest.importorskip("playwright.sync_api")
    jobs, document, media = preparation
    entered, release = threading.Event(), threading.Event()
    probe = media.probe

    async def hold_before_hash(source, context):
        entered.set()
        assert await asyncio.to_thread(release.wait, 45)
        return await probe(source, context)

    monkeypatch.setattr(media, "probe", hold_before_hash)
    with workspace(jobs.repository) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            assert post(base, "/api/prepare-media-batch", document)[0] == 202
            assert entered.wait(5)
            job = _read(base, "/api/runs", document["project"])["activePreparation"]
            first, second, _ = job["progress"]["items"]
            assert first["sourceSha256"] is None and second["sourceSha256"] is None
            page = browser.new_page()
            errors, writes = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda req: writes.append(req.url) if req.method == "POST" else None)
            page.goto(base + "/studio")
            pending = page.locator(".pending-recording")
            pw.expect(pending).to_have_count(3)
            active = page.locator(f'[data-import-run="{first["runId"]}"]')
            pw.expect(active).to_contain_text("本机准备中")
            active.get_by_role("button", name="从项目移除").click()
            active.get_by_role("button", name="取消").click()
            assert not writes
            active.get_by_role("button", name="从项目移除").click()
            active.get_by_role("button", name="确认移除").click()
            pw.expect(active).to_have_count(0)
            page.reload()
            pw.expect(pending).to_have_count(2)
            page.get_by_text("已移除素材（1）", exact=True).click()
            page.get_by_role("button", name="恢复导入").click()
            pw.expect(pending).to_have_count(3)
            page.get_by_role("button", name="导入记录", exact=True).click()
            dialog = page.get_by_role("dialog", name="导入记录")
            queued = dialog.locator(f'li[data-run="{second["runId"]}"]').first
            queued.locator('[data-import-action="remove"]').click()
            queued.locator('[data-import-action="confirm"]').click()
            pw.expect(queued).to_have_attribute("data-import-removed", "import")
            dialog.get_by_role("button", name="关闭", exact=True).click()
            release.set()
            pw.expect(page.locator(".recordings-list .recording")).to_have_count(2, timeout=15000)
            pw.expect(pending).to_have_count(0)
            page.reload()
            pw.expect(page.locator(".recordings-list .recording")).to_have_count(2)
            page.get_by_role("button", name="导入记录", exact=True).click()
            pw.expect(queued).to_have_attribute("data-import-removed", "import")
            pw.expect(queued.get_by_role("button", name="预览原片")).to_have_count(0)
            pw.expect(queued.get_by_role("button", name="分析素材")).to_have_count(0)
            queued.locator('[data-import-action="restore"]').click()
            pw.expect(queued.get_by_role("button", name="预览原片")).to_be_visible()
            dialog.get_by_role("button", name="关闭", exact=True).click()
            pw.expect(page.locator(".recordings-list .recording")).to_have_count(3)
            assert not errors
            assert writes == [base + "/api/studio/materials"] * 4
            assert len(media.probes) == len(media.extractions) == 3
        finally:
            release.set()
            browser.close()


@pytest.mark.browser
def test_duplicate_during_extraction_stays_separate_and_history_reloads(preparation, monkeypatch):  # noqa: F811
    pw = pytest.importorskip("playwright.sync_api")
    jobs, document, media = preparation
    one = {**document, "paths": document["paths"][:1]}
    original = wait_job(jobs, jobs.submit(one))["progress"]["items"][0]
    entered, release = threading.Event(), threading.Event()
    preprocess = media.preprocess

    async def hold_after_registration(*args, **kwargs):
        entered.set()
        assert await asyncio.to_thread(release.wait, 45)
        return await preprocess(*args, **kwargs)

    monkeypatch.setattr(media, "preprocess", hold_after_registration)
    with workspace(jobs.repository) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            assert post(base, "/api/prepare-media-batch", one)[0] == 202
            assert entered.wait(5)
            payload = _read(base, "/api/runs", one["project"])
            job = payload["activePreparation"]
            item = job["progress"]["items"][0]
            assert item["sourceSha256"] == original["sourceSha256"]
            assert len(payload["runs"]) == 2
            first, other = browser.new_page(), browser.new_page()
            for page in (first, other):
                page.goto(base + "/studio")
                pw.expect(page.locator(".pending-recording")).to_have_count(1)
                pw.expect(page.locator(".recordings-list .recording button.row")).to_be_enabled()
            pending = first.locator(".pending-recording")
            pending.get_by_role("button", name="从项目移除").click()
            pending.get_by_role("button", name="确认移除").click()
            pw.expect(pending).to_have_count(0)
            release.set()
            pw.expect(other.locator(".pending-recording")).to_have_count(0, timeout=15000)
            rows = _read(base, "/api/runs", one["project"])["runs"]
            assert [r["id"] for r in rows if not r.get("removed")] == [original["runId"]]
            other.get_by_role("button", name="导入记录", exact=True).click()
            batch_node = other.locator(f'details[data-batch="{job["batchId"]}"]')
            batch_node.locator("summary").click()
            pw.expect(batch_node.locator('[data-import-action="restore"]')).to_be_visible()
            pw.expect(batch_node.get_by_role("button", name="预览原片")).to_have_count(0)
            batch_node.locator('[data-import-action="restore"]').click()
            pw.expect(batch_node.get_by_role("button", name="预览原片")).to_be_visible()
            other.get_by_role("dialog", name="导入记录").get_by_role("button", name="关闭").click()
            pw.expect(other.locator(".recordings-list .recording")).to_have_count(1)
            pw.expect(other.locator(".recordings-list summary")).to_contain_text("分析记录（2）")
            # A different window hides the same run while this tab still has both versions.
            body = {
                "project": one["project"],
                "batchId": job["batchId"],
                "runId": item["runId"],
                "removed": True,
            }
            assert post(base, "/api/studio/materials", body, Origin=base)[0] == 200
            other.get_by_role("button", name="导入记录", exact=True).click()
            batch_node.locator("summary").click()
            pw.expect(batch_node.locator('[data-import-action="restore"]')).to_be_visible()
            pw.expect(batch_node.get_by_role("button", name="分析素材")).to_have_count(0)
        finally:
            release.set()
            browser.close()
