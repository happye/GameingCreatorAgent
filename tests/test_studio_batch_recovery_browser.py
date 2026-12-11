"""Restored analysis batches stay read-only until an explicit task decision."""

from urllib.parse import parse_qs, urlsplit

import pytest
from test_analysis_batch_restart import crash_worker, interrupted_project
from test_inspection_http import workspace
from test_material_tasks_http import unknown_attempt

pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def test_hub_opens_previous_crashed_batch_without_posting(tmp_path):
    project = interrupted_project(tmp_path, "during")
    crash_worker(tmp_path, "before")
    unknown_attempt(project, run_id="run-002")
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        writes = []
        try:
            page = browser.new_page()

            def read_only(route):
                if route.request.method not in {"GET", "HEAD"}:
                    writes.append(route.request.url)
                    return route.abort()
                return route.continue_()

            page.route("**/api/**", read_only)
            page.goto(base + "/studio")
            page.get_by_role("tab", name="总览", exact=True).click()
            page.locator('[data-capability="P052"] button').click()
            dialog = page.get_by_role("dialog", name="批量分析")
            pw.expect(dialog).to_contain_text("4 段停止或未发送")
            dialog.get_by_role("button", name="上一批").click()
            pw.expect(dialog.get_by_role("button", name="下一批记录")).to_be_visible()
            pw.expect(dialog).to_contain_text("1 段状态未知")
            pw.expect(dialog).to_contain_text("另有 1 次费用未确认")
            pw.expect(dialog).to_contain_text("未发送")
            dialog.get_by_role("button", name="核对原任务").click()
            detail = dialog.get_by_label("单条录像的分析接续")
            pw.expect(detail).to_contain_text("另有 1 次费用未确认")
            pw.expect(detail.get_by_role("button", name="开始分析")).to_have_count(0)
            assert not writes
        finally:
            browser.close()


def test_restored_batch_requires_explicit_inspection(tmp_path):
    batch = {
        "schemaVersion": "analysis-batch-v1",
        "project": "artifacts/demo",
        "batchId": "b" * 32,
        "restored": True,
        "externalActive": True,
        "status": "interrupted",
        "items": [
            {
                "runId": "done",
                "status": "finished",
                "result": {"status": "completed", "runId": "done"},
            },
            {"runId": "failed", "status": "failed"},
            {
                "runId": "pending",
                "status": "unknown",
                "cost": {
                    "remoteRequests": 1,
                    "remoteFrames": None,
                    "knownCny": "0.4",
                    "unknownAttempts": 1,
                },
            },
            {"runId": "waiting", "status": "skipped"},
            {"runId": "changed", "status": "skipped", "unavailable": True},
        ],
    }
    reads, tasks, writes = [], [], []

    def respond(route):
        request = route.request
        url = urlsplit(request.url)
        if request.method != "GET":
            writes.append(url.path)
            return route.fulfill(status=403)
        if url.path == "/api/analyze-batch":
            reads.append(parse_qs(url.query))
            return route.fulfill(json=batch)
        if url.path == "/api/tasks":
            tasks.append(parse_qs(url.query))
        return route.fulfill(status=404, json={"message": "请核对原任务费用"})

    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.route("**/api/**", respond)
            page.route(
                "**/batch-test",
                lambda route: route.fulfill(body="<main></main>", content_type="text/html"),
            )
            page.goto(base + "/batch-test")
            page.evaluate(
                """async ({project, items}) => {
                const {h, render} = await import('/assets/vendor/preact.module.js');
                const {BatchAnalysis} = await import('/assets/studio/batch-analysis.js');
                const runs = items.map(({runId, status}) => ({
                    id: runId, sourceName: runId + '.mp4', preparedPreview: true,
                    completedEligible: status === 'finished', sourceSha256: 'a'.repeat(64)
                }));
                render(h(BatchAnalysis, {project, runs, onResult: id => window.result = id}),
                    document.querySelector('main'));
            }""",
                batch,
            )
            dialog = page.get_by_role("dialog", name="批量分析")
            pw.expect(dialog).to_contain_text("另一个工作台仍在运行")
            for label in ["停止批量分析", "查看接续选项", "核对原任务", "选择下一批"]:
                pw.expect(dialog.get_by_role("button", name=label)).to_have_count(0)
            batch.update(externalActive=False, storageError="批次记录未能更新")
            dialog.get_by_role("button", name="刷新批次记录").click()
            pw.expect(dialog.get_by_role("alert")).to_have_text("批次记录未能更新")
            project = [batch["project"]]
            assert reads == [
                {"project": project},
                {"project": project, "batch": [batch["batchId"]]},
            ]
            status = dialog.get_by_role("status")
            pw.expect(status).to_contain_text("已中断 · 1 / 5 段完成 · 1 段失败")
            pw.expect(status).to_contain_text("1 段状态未知")
            pw.expect(status).not_to_contain_text("处理中或排队")
            pw.expect(dialog).to_contain_text("不会自动重发")
            pw.expect(dialog).to_contain_text("抽帧数量未确认")
            pw.expect(dialog).to_contain_text("¥0.4")
            changed = dialog.get_by_role("listitem").filter(has_text="changed.mp4")
            pw.expect(changed).to_contain_text("原录像或配置已变化")
            pw.expect(changed.get_by_role("button")).to_have_count(0)
            pw.expect(dialog.get_by_role("button", name="查看接续选项")).to_have_count(2)
            dialog.get_by_role("button", name="查看结果").click()
            assert page.evaluate("window.result") == "done"
            assert tasks == []
            dialog.get_by_role("button", name="核对原任务").click()
            detail = dialog.get_by_label("单条录像的分析接续")
            pw.expect(detail.get_by_role("alert")).to_contain_text("请核对原任务费用")
            assert tasks == [{"project": project, "run": ["pending"], "limit": ["1"]}]
            detail.get_by_role("button", name="返回批量分析").click()
            dialog.get_by_role("button", name="选择下一批").click()
            pw.expect(dialog.get_by_role("checkbox")).to_have_count(4)
            pw.expect(dialog.locator("input:checked")).to_have_count(0)
            assert writes == []
        finally:
            browser.close()
