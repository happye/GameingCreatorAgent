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
            page.get_by_role("tab", name="素材", exact=True).click()
            page.get_by_role("button", name="批量分析", exact=True).click()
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


def test_exact_batch_consent_excludes_invalid_caps_and_posts_original_strings(tmp_path):
    caps = {"a" * 32: "0.07", "b" * 32: "1.10", "c" * 32: "0x10", "d" * 32: "2.00"}
    project = "artifacts/demo"
    writes = []

    def respond(route):
        request = route.request
        url = urlsplit(request.url)
        if request.method != "GET":
            writes.append((url.path, request.post_data_json))
            return route.fulfill(status=403, json={"message": "模拟确认已收到"})
        if url.path == "/api/analyze-reuse":
            return route.fulfill(
                json={
                    "schemaVersion": "analysis-window-reuse-quote-v1",
                    "project": project,
                    "runId": parse_qs(url.query)["run"][0],
                    "sourceSha256": "a" * 64,
                    "eligible": False,
                    "quoteSha256": None,
                    "windows": 1,
                    "matchedWindows": 0,
                }
            )
        if url.path != "/api/tasks":
            return route.fulfill(status=404)
        run = parse_qs(url.query)["run"][0]
        task = {
            "runId": run,
            "sourceName": "same.mp4" if run[0] in "ab" else run + ".mp4",
            "sourceSha256": "a" * 64,
            "phase": "media_prepared",
            "cost": {"remoteRequests": 0},
            "nextAction": "analyze",
            "requiresRetryConfirmation": False,
            "continuationBlockers": [],
            **({"batchQuoteSha256": run * 2} if not run.startswith("d") else {}),
            "configuration": {"maxCostCny": caps[run]},
            "progress": {"coverageFits": True, "plannedWindows": 1, "plannedUploadFrames": 2},
        }
        return route.fulfill(
            json={
                "schemaVersion": "material-tasks-v2",
                "project": project,
                "snapshotOnly": True,
                "tasks": [task],
            }
        )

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
                """async ([project, ids])=>{
                const {h, render}=await import('/assets/vendor/preact.module.js');
                const {BatchAnalysis}=await import('/assets/studio/batch-analysis.js');
                const runs=ids.map(id=>({id,sourceName:'ab'.includes(id[0])?'same.mp4':id+'.mp4',preparedPreview:true,sourceSha256:'a'.repeat(64)}));
                render(h(BatchAnalysis,{project,runs}),document.querySelector('main'));
            }""",
                [project, list(caps)],
            )
            dialog = page.get_by_role("dialog", name="批量分析")
            dialog.get_by_role("button", name="全选待分析").click()
            for initial in "ab":
                pw.expect(
                    dialog.get_by_role("checkbox", name="same.mp4 · 任务 " + initial * 8)
                ).to_be_checked()
            dialog.get_by_role("button", name="核对所选素材（4）").click()
            for initial in "ab":
                pw.expect(
                    dialog.get_by_text("same.mp4 · 任务 " + initial * 8, exact=True)
                ).to_have_attribute("title", initial * 32)
            pw.expect(dialog.get_by_label("未纳入本批的录像")).to_contain_text("c" * 32)
            pw.expect(dialog.get_by_label("未纳入本批的录像")).to_contain_text("缺少有效的报价摘要")
            pw.expect(dialog.get_by_text("合计最高 ¥1.17", exact=False)).to_have_count(2)
            start = dialog.get_by_role("button", name="开始批量分析")
            pw.expect(start).to_be_disabled()
            assert writes == []
            dialog.get_by_role("checkbox", name="同意分析以上素材，确认合计最高 ¥1.17").check()
            start.click()
            pw.expect(dialog.get_by_role("alert")).to_have_text("模拟确认已收到")
            assert writes == [
                (
                    "/api/analyze-batch",
                    {
                        "project": project,
                        "consent": True,
                        "items": [
                            {"runId": run, "confirmedMaxCny": caps[run], "quoteSha256": run * 2}
                            for run in list(caps)[:2]
                        ],
                    },
                )
            ]
            pw.expect(start).to_be_disabled()
        finally:
            browser.close()
