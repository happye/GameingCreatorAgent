"""A new Studio project prepares real tasks and resumes only on a user action."""

import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from test_inspection_http import workspace
from test_media_batch import batch  # noqa: F401
from test_media_preparation_jobs import preparation  # noqa: F401

from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004, QWEN4_MAX
from gamingcreator.infrastructure.media_batch_files import MediaBatchFiles

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def check_analysis_handoff(page, saved_batch, project, run):
    if not saved_batch.get_attribute("open"):
        saved_batch.locator("summary").click()
    row = saved_batch.locator(f'[data-run="{run}"]')
    check = row.get_by_role("button", name="分析素材", exact=True)
    command = row.get_by_label("分析命令（PowerShell）")
    with page.expect_response(lambda response: "/api/tasks?" in response.url) as checked:
        check.click()
    assert checked.value.request.method == "GET"
    assert parse_qs(urlsplit(checked.value.url).query) == {
        "project": [project],
        "run": [run],
        "limit": ["1"],
        "handoff": ["1"],
    }
    if os.name != "nt":
        # POSIX absolute paths cannot be offered as runnable Windows commands.
        playwright.expect(row.get_by_role("alert")).to_contain_text("冻结的分析命令无法核对")
        playwright.expect(command).to_have_count(0)
        return
    row.get_by_text("命令行备用方式", exact=True).click()
    playwright.expect(command).to_be_visible()
    lines = command.input_value().splitlines()
    assert lines[2].strip() == r". '.\scripts\env.ps1'"
    assert lines[-2].endswith(f"--resume '{run}'")

    def change_source(route):
        response = route.fetch()
        payload = response.json()
        original = payload["tasks"][0]["nextCommand"][2]
        name = original.replace("\\", "/").split("/")[-1]
        payload["tasks"][0]["nextCommand"][2] = rf"C:\different\{name}"
        route.fulfill(response=response, json=payload)

    pattern = "**/api/tasks?*"
    page.route(pattern, change_source)
    check.click()
    playwright.expect(row.get_by_role("alert")).to_contain_text("冻结的分析命令无法核对")
    playwright.expect(command).to_have_count(0)
    page.unroute(pattern, change_source)


def check_late_startup_cannot_override_open(page, open_dialog, dialog, project_select, project):
    held = []

    def delay_first(route):
        if held:
            route.continue_()
        else:
            held.append(route)

    page.evaluate("localStorage.removeItem('studio-v1')")
    page.route("**/api/projects", delay_first)
    page.reload(wait_until="domcontentloaded")
    open_dialog.click()
    dialog.get_by_role("button", name="series 浏览文件夹").click()
    dialog.get_by_role("button", name=f"recordings {project}").click()
    playwright.expect(project_select).to_have_value(project)
    assert len(held) == 1
    held[0].fulfill(json={"projects": [{"path": "artifacts/other", "name": "Other"}]})
    page.evaluate(
        "new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    playwright.expect(project_select).to_have_value(project)


def check_selected_analysis(page, project, run):
    sent = []
    path = "**/api/analyze*"
    active = {
        "schemaVersion": "analysis-job-v1",
        "project": project,
        "runId": run,
        "jobId": "a" * 32,
        "status": "running",
    }

    def respond(route):
        query = parse_qs(urlsplit(route.request.url).query)
        if route.request.method == "POST":
            sent.append(route.request.post_data_json)
            return route.fulfill(status=202, json=active)
        if "run" in query:
            return route.fulfill(status=404, json={"message": "尚无分析任务"})
        return route.fulfill(
            json={
                **active,
                "status": "finished",
                "result": {"runId": run, "status": "completed"},
                "task": {
                    "cost": {
                        "remoteRequests": 3,
                        "remoteFrames": 27,
                        "knownCny": "0.01916784",
                        "unknownAttempts": 1,
                    },
                },
            }
        )

    page.route(path, respond)
    page.get_by_label("素材箱", exact=True).get_by_role(
        "button", name="分析素材", exact=True
    ).click()
    dialog = page.get_by_role("dialog", name="分析素材")
    start = dialog.get_by_role("button", name="确认分析", exact=False)
    playwright.expect(start).to_be_disabled()
    assert not sent
    dialog.get_by_role("checkbox", name="同意本次内容分析费用").check()
    start.click()
    assert sent == [{"project": project, "runId": run, "confirmedMaxCny": "5", "consent": True}]
    playwright.expect(dialog.get_by_text("按用量估算", exact=False)).to_contain_text("¥0.01916784")
    playwright.expect(dialog.get_by_text("另有 1 次费用未确认。", exact=False)).to_be_visible()
    dialog.get_by_role("button", name="回到这段素材").click()
    playwright.expect(dialog).to_have_count(0)
    page.unroute(path, respond)


def check_gap_repair(page, project, run, derivative):
    stage = {"stageId": "vision-000002", "startUs": 7000000, "endUs": 11000000, "frames": 9}
    sent = []
    state = {"status": "ready"}
    source = {}

    def task_response(route):
        response = route.fetch()
        payload = response.json()
        task = payload["tasks"][0]
        source["sha"] = task["sourceSha256"]
        task.update(
            phase="analysis_coverage_gap",
            progress={"completedVisionWindows": 29, "plannedWindows": 30},
            coverageGapSummary={"rejectedWindows": [stage]},
        )
        route.fulfill(response=response, json=payload)

    def repair_response(route):
        if route.request.method == "POST":
            sent.append(route.request.post_data_json)
            state["status"] = "running"
            route.abort()  # The request may have succeeded while its response was lost.
            return
        assert parse_qs(urlsplit(route.request.url).query) == {"project": [project], "run": [run]}
        route.fulfill(
            json={
                "schemaVersion": "analysis-gap-repair-v1",
                "project": project,
                "runId": run,
                "sourceSha256": source["sha"],
                "repairRunId": derivative,
                "quoteSha256": "b" * 64,
                "maxCostCny": "0.5",
                "targets": [stage],
                **state,
            }
        )

    task_pattern = "**/api/tasks?*"
    repair_pattern = "**/api/analyze-gap*"
    page.route(task_pattern, task_response)
    page.route(repair_pattern, repair_response)
    open_card = page.get_by_label("素材箱", exact=True).get_by_role("button", name="分析素材")
    dialog = page.get_by_role("dialog", name="分析素材")
    open_card.click()
    repair = dialog.get_by_label("缺口补分析")
    confirm = repair.get_by_role("button", name="确认补分析", exact=False)
    playwright.expect(confirm).to_be_disabled()
    assert not sent
    repair.get_by_role("checkbox", name="同意发送上述画面", exact=False).check()
    repair.get_by_role("button", name="暂不补分析，保留现有结果").click()
    playwright.expect(repair).to_contain_text("本次不补分析，未发送画面")
    playwright.expect(dialog).to_contain_text("29 / 30")
    playwright.expect(confirm).to_have_count(0)
    repair.get_by_role("button", name="重新核对补分析费用").click()
    playwright.expect(confirm).to_be_disabled()
    assert not sent
    repair.get_by_role("checkbox", name="同意发送上述画面", exact=False).check()
    confirm.click()
    playwright.expect(repair).to_contain_text("正在补分析")
    assert sent == [
        {
            "project": project,
            "runId": run,
            "quoteSha256": "b" * 64,
            "confirmedMaxCny": "0.5",
            "consent": True,
        }
    ]
    dialog.get_by_role("button", name="关闭", exact=True).click()
    state["status"] = "completed"
    open_card.click()
    repair.get_by_role("button", name="打开补全后的分析", exact=True).click()
    playwright.expect(dialog).to_have_count(0)
    playwright.expect(
        page.locator(f'section.viewer video[src*="run={derivative}"]')
    ).to_be_visible()
    assert len(sent) == 1
    page.unroute(task_pattern, task_response)
    page.unroute(repair_pattern, repair_response)


def check_batch_analysis_recovery(page, project, runs):
    failed, completed, excluded = runs
    requests = []
    recovery = {}
    status_available = False
    terminal = {
        "schemaVersion": "analysis-batch-v1",
        "project": project,
        "batchId": "b" * 32,
        "status": "finished",
        "items": [
            {"runId": failed, "status": "failed", "error": {"message": "响应格式有误"}},
            {
                "runId": completed,
                "status": "finished",
                "result": {"runId": completed, "status": "completed"},
            },
        ],
    }
    running = {
        **terminal,
        "status": "running",
        "items": [{"runId": failed, "status": "running"}, {"runId": completed, "status": "queued"}],
    }

    def respond(route):
        request = route.request
        path = urlsplit(request.url).path
        if request.method == "POST":
            requests.append((path, request.post_data_json))
            return route.fulfill(status=202, json=running)
        if path == "/api/analyze-reuse":
            return route.continue_()
        if path == "/api/analyze-batch":
            if not requests:
                return route.fulfill(status=404)
            if not status_available:
                return route.fulfill(status=503, json={"message": "分析状态暂不可用"})
            return route.fulfill(json=terminal)
        if path == "/api/analyze-recovery" and recovery:
            return route.fulfill(json=recovery)
        return route.fulfill(status=404, json={"message": "费用状态未确认，请先核对账本"})

    def tasks(route):
        response = route.fetch()
        payload = response.json()
        task = payload["tasks"][0]
        if task["runId"] == excluded or (task["runId"] == failed and requests):
            task["errorCode"] = "provider.schema"
        route.fulfill(response=response, json=payload)

    page.route("**/api/analyze*", respond)
    page.route("**/api/tasks?*", tasks)
    open_batch = page.get_by_role("button", name="批量分析", exact=True)
    page.get_by_role("button", name="分析全部待处理素材（3）", exact=True).click()
    dialog = page.get_by_role("dialog", name="批量分析")
    playwright.expect(dialog.get_by_label("未纳入本批的录像")).to_contain_text("单独确认安全接续")
    dialog.get_by_label("同意分析以上素材", exact=False).check()
    dialog.get_by_role("button", name="开始批量分析").click()
    playwright.expect(dialog.get_by_role("alert")).to_contain_text("正在重试。分析状态暂不可用")
    status_available = True
    playwright.expect(dialog.get_by_role("status")).to_contain_text(
        "部分完成 · 1 / 2 段完成 · 1 段失败"
    )
    playwright.expect(dialog.get_by_role("alert")).to_have_count(0)
    dialog.get_by_role("button", name="关闭", exact=True).click()
    open_batch.click()
    dialog.get_by_role("button", name="查看接续选项").click()
    detail = dialog.get_by_label("单条录像的分析接续")
    playwright.expect(detail.get_by_role("alert")).to_contain_text("费用状态未确认，请先核对账本")
    playwright.expect(detail.get_by_role("button", name="确认接续", exact=False)).to_have_count(0)
    source = page.request.get(
        urlsplit(page.url)._replace(path="/api/tasks", query="", fragment="").geturl(),
        params={"project": project, "run": failed, "limit": 1},
    ).json()["tasks"][0]
    recovery.update(
        {
            "schemaVersion": "analysis-recovery-quote-v1",
            "project": project,
            "runId": failed,
            "sourceSha256": source["sourceSha256"],
            "policyVersion": "isolate-schema-v1",
            "quoteSha256": "e" * 64,
            "maxCostCny": "5",
            "remainingCny": "4",
            "completedStageIds": ["window-1"],
            "rejectedStageIds": ["window-2"],
            "plannedWindows": 3,
            "remainingWindows": 1,
            "remainingFrames": 9,
        }
    )
    detail.get_by_role("button", name="刷新分析状态").click()
    playwright.expect(
        detail.get_by_text("继续分析会发送剩下 1 段的 9 张采样图", exact=False)
    ).to_be_visible()
    playwright.expect(detail.get_by_role("button", name="确认接续", exact=False)).to_be_disabled()
    detail.get_by_role("button", name="返回批量分析").click()
    playwright.expect(dialog.get_by_role("button", name="查看结果")).to_be_visible()
    assert len(requests) == 1 and requests[0][0] == "/api/analyze-batch"
    submitted = requests[0][1]["items"]
    assert {item["runId"] for item in submitted} == {failed, completed}
    assert len({item["quoteSha256"] for item in submitted}) == 2
    assert (
        next(item["quoteSha256"] for item in submitted if item["runId"] == failed)
        == source["batchQuoteSha256"]
    )
    dialog.get_by_role("button", name="关闭", exact=True).click()
    page.unroute("**/api/tasks?*", tasks)
    page.unroute("**/api/analyze*", respond)


@pytest.mark.parametrize(
    ("profile", "provider", "model_id", "price"),
    [
        pytest.param("qwen4-max", "bailian", "qwen4-max", QWEN4_MAX, id="default-qwen"),
        pytest.param(
            "detailed",
            "deepseek",
            "deepseek-flash",
            DEEPSEEK_FLASH_20261004,
            id="explicit-deepseek",
        ),
    ],
)
def test_studio_import_remembers_and_explicitly_resumes_nested_project(
    preparation,  # noqa: F811
    profile,
    provider,
    model_id,
    price,
):
    jobs, document, media = preparation
    project = "artifacts/series/recordings"
    (jobs.repository / "artifacts/series").mkdir(parents=True, exist_ok=True)
    detailed = "config.detailed-v6.example.json"
    (jobs.repository / detailed).write_bytes(
        (Path(__file__).resolve().parents[1] / detailed).read_bytes()
    )
    bad = list(media.bundles)[1]
    media.bad.add(bad)
    with workspace(jobs.repository) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 950})
            errors, posts, picks, inspections = [], [], [], []
            native_picks = []
            page.on("pageerror", lambda error: errors.append(str(error)))

            def allow_local_preparation(route):
                if urlsplit(route.request.url).path == "/api/inspect":
                    inspections.append(route.request.url)
                if route.request.method == "POST":
                    if route.request.url == f"{base}/api/studio/projects":
                        assert route.request.post_data_json == {"project": project}
                        return route.continue_()
                    if route.request.url == f"{base}/api/studio/reuse-analysis":
                        assert route.request.post_data_json == {"project": project}
                        return route.continue_()
                    if route.request.url == f"{base}/api/studio/native-videos":
                        native_picks.append(route.request.post_data_json)
                        return route.fulfill(
                            json={
                                "videos": []
                                if len(native_picks) == 1
                                else [{"name": "系统选片", "path": document["paths"][0]}]
                            }
                        )
                    if route.request.url == f"{base}/api/studio/local-picker":
                        picks.append(route.request.post_data_json)
                        folder = route.request.post_data_json["folder"]
                        second = "G:/GameVideos/实机"
                        videos = [
                            {"name": f"实机视频 {index}", "path": path}
                            for index, path in enumerate(document["paths"], 1)
                        ]
                        assert folder in {"", second}
                        route.fulfill(
                            json={
                                "folder": folder or "G:/GameVideos",
                                "parent": "G:/GameVideos" if folder else "G:/",
                                "locations": [],
                                "folders": [] if folder else [{"name": "实机", "path": second}],
                                "videos": videos[1:] if folder else videos[:1],
                            }
                        )
                        return
                    posts.append(route.request.post_data_json)
                    if route.request.url != f"{base}/api/prepare-media-batch":
                        route.abort()
                        return
                route.continue_()

            page.route("**/api/**", allow_local_preparation)
            page.goto(f"{base}/studio")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            open_dialog = page.get_by_role("button", name="新建剪辑项目", exact=True)
            open_project = page.get_by_role("button", name="打开已有项目", exact=True)
            browser_dialog = page.get_by_role("dialog", name="打开已有项目")
            dialog = page.get_by_role("dialog", name="新建剪辑项目")
            open_dialog.click()
            playwright.expect(dialog.get_by_role("button", name="选择视频")).to_have_count(0)
            dialog.get_by_label("项目名称").fill("recordings")
            held = []
            directory = "**/api/studio/project-locations?folder=artifacts"
            page.route(directory, lambda route: held.append(route))
            with page.expect_request(directory):
                dialog.get_by_role("button", name="更改工作目录").click()
            playwright.expect(dialog.get_by_text("正在读取目录…", exact=True)).to_be_visible()
            playwright.expect(dialog.get_by_role("button", name="关闭")).to_be_enabled()
            playwright.expect(dialog.get_by_label("项目名称")).to_be_editable()
            assert len(held) == 1
            held[0].fulfill(response=held[0].fetch())
            page.unroute(directory)
            dialog.get_by_role("button", name="series 浏览文件夹").click()
            dialog.get_by_role("button", name="使用这个目录").click()
            playwright.expect(dialog.get_by_text(f"保存到 {project}", exact=True)).to_be_visible()
            with page.expect_response(f"{base}/api/studio/projects") as created:
                dialog.get_by_role("button", name="创建项目").click()
            assert created.value.status == 201
            playable_project = page.get_by_label("项目", exact=True)
            playwright.expect(playable_project).to_have_value(project)
            playwright.expect(page.get_by_role("tab", name="剪辑", exact=True)).to_have_attribute(
                "aria-selected", "true"
            )
            assert not posts and not picks
            page.get_by_role("button", name="添加素材", exact=True).click()
            dialog = page.get_by_role("dialog", name="添加素材")
            playwright.expect(dialog.get_by_text("高级选项", exact=True)).to_have_count(0)
            native = dialog.get_by_role("button", name="选择视频…", exact=True)
            with page.expect_response(f"{base}/api/studio/native-videos"):
                native.click()
            playwright.expect(native).to_be_enabled()
            playwright.expect(dialog.get_by_label("已选视频")).to_have_count(0)
            native.click()
            playwright.expect(dialog.get_by_label("已选视频")).to_contain_text("系统选片")
            dialog.get_by_role("button", name="移除 系统选片").click()
            assert native_picks == [{}, {}] and not posts and not picks
            dialog.get_by_role("button", name="用工作台浏览目录").click()
            dialog.get_by_role("checkbox", name="实机视频 1", exact=True).check()
            dialog.get_by_role("button", name="实机 文件夹", exact=True).click()
            for index in (2, 3):
                dialog.get_by_role("checkbox", name=f"实机视频 {index}", exact=True).check()
            playwright.expect(dialog.get_by_label("已选视频").locator("li")).to_have_count(3)
            playwright.expect(
                dialog.get_by_text("本机会查找已有的分析结果，不上传画面", exact=False)
            ).to_be_visible()
            model = dialog.get_by_label("画面解析模型")
            playwright.expect(model).to_have_value("qwen4-max")
            playwright.expect(model.locator("option")).to_have_text(
                ["阿里云百炼（北京） · qwen4-max", "DeepSeek · deepseek-flash"]
            )
            if profile != "qwen4-max":
                model.select_option(profile)
            dialog.get_by_role("button", name="添加到此项目").click()
            playwright.expect(dialog.get_by_text("部分准备完成", exact=False)).to_be_visible(
                timeout=15000
            )
            playwright.expect(dialog.get_by_label("以前导入的素材")).to_have_count(0)
            playwright.expect(dialog.get_by_role("button", name="重试未完成录像")).to_be_enabled()
            original = dialog.locator("[data-run]").evaluate_all(
                "rows => rows.map(r => r.dataset.run)"
            )
            assert len(original) == 3 and len(posts) == 1
            assert posts[0]["paths"] == document["paths"]
            assert posts[0]["profile"] == profile
            batch_id = page.request.get(
                f"{base}/api/media-batches", params={"project": project}
            ).json()["batches"][0]["batchId"]
            config = MediaBatchFiles(jobs.repository / project, batch_id).load()[0].config
            assert (config.provider, config.model, config.price_version) == (
                provider,
                model_id,
                price.version,
            )
            dialog.get_by_role("button", name="关闭", exact=True).click()
            page.get_by_role("tab", name="素材", exact=True).click()
            playwright.expect(
                page.locator(".media-bin .recordings-list button.row").first
            ).to_be_enabled()
            assert len(posts) == 1
            page.reload()
            open_project.click()
            browser_dialog.get_by_role("button", name="series 浏览文件夹").click()
            browser_dialog.get_by_role("button", name="查看 recordings 的导入记录").click()
            dialog = page.get_by_role("dialog", name="导入记录")
            batch = dialog.locator("[data-batch]")
            playwright.expect(batch).to_have_attribute("data-batch", batch_id)
            assert len(posts) == 1

            media.bad.remove(bad)
            stale_reads = []

            def delay_publication(route):
                response = route.fetch()
                payload = response.json()
                runs = payload.get("runs", [])
                if not stale_reads and any(
                    run["id"] == original[1] and run["preparedPreview"] for run in runs
                ):
                    stale_reads.append(True)
                    payload["runs"] = [run for run in runs if run["id"] != original[1]]
                    return route.fulfill(response=response, json=payload)
                return route.fulfill(response=response)

            page.route("**/api/runs?*", delay_publication)
            batch.get_by_role("button", name="继续导入").click()
            playwright.expect(batch.locator('[data-preparation-state="prepared"]')).to_have_count(
                3, timeout=15000
            )
            assert original == batch.locator("[data-run]").evaluate_all(
                "rows => rows.map(r => r.dataset.run)"
            )
            assert posts[1] == {"project": project, "resume": batch_id, "timeoutSeconds": 3600}
            playwright.expect(page.locator(".media-bin .recordings-list button.row")).to_have_count(
                3
            )
            assert stale_reads == [True]
            page.unroute("**/api/runs?*", delay_publication)
            check_analysis_handoff(page, batch, project, original[0])
            target_run = original[-1]
            delayed = []
            page.route("**/api/runs?*", lambda route: delayed.append(route))
            # Nested project discovery verifies the path before the dialog closes.
            page.route("**/api/runs?*", lambda route: route.continue_(), times=1)
            batch.locator(f'[data-run="{target_run}"]').get_by_role(
                "button", name="预览原片"
            ).click()
            playwright.expect(dialog).to_be_hidden()
            playwright.expect(page.locator("section.viewer video")).to_have_count(0)
            playwright.expect(page.get_by_role("button", name="播放", exact=True)).to_be_disabled()
            page.unroute("**/api/runs?*")
            assert delayed
            for route in delayed:
                route.continue_()
            playwright.expect(
                page.locator(f'section.viewer video[src*="run={target_run}"]')
            ).to_be_visible()
            playwright.expect(playable_project).to_have_value(project)
            playwright.expect(
                page.get_by_text(
                    "原片可预览。点「本机分片」按镜头切出预览片段，免费。按内容搜索需要语义分析。"
                )
            ).to_be_visible()
            check_selected_analysis(page, project, target_run)
            check_gap_repair(page, project, target_run, original[0])
            check_batch_analysis_recovery(page, project, original)
            page.reload()
            playwright.expect(playable_project).to_have_value(project)
            open_project.click()
            browser_dialog.get_by_role("button", name="series 浏览文件夹").click()
            choice = browser_dialog.get_by_role("button", name=f"recordings {project}")
            if hasattr((jobs.repository / project / "timeline.sqlite3").stat(), "st_birthtime"):
                playwright.expect(choice.locator("time")).to_contain_text("创建于")
            choice.click()
            playwright.expect(page.get_by_role("tab", name="剪辑", exact=True)).to_have_attribute(
                "aria-selected", "true"
            )
            check_late_startup_cannot_override_open(
                page, open_project, browser_dialog, playable_project, project
            )
            assert (
                len(posts) == 2
                and picks == [{"folder": ""}, {"folder": "G:/GameVideos/实机"}]
                and not errors
            ), (posts, errors)
            assert not inspections
        finally:
            browser.close()
