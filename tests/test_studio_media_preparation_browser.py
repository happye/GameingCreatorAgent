"""A new Studio project prepares real tasks and resumes only on a user action."""

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from test_inspection_http import workspace
from test_media_batch import batch  # noqa: F401
from test_media_preparation_jobs import preparation  # noqa: F401

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def check_analysis_handoff(page, saved_batch, project, run):
    if not saved_batch.get_attribute("open"):
        saved_batch.locator("summary").click()
    row = saved_batch.locator(f'[data-run="{run}"]')
    check = row.get_by_role("button", name="查看语义分析说明")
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
    dialog.get_by_role("button", name="选择项目文件夹…").click()
    playwright.expect(project_select).to_have_value(project)
    assert len(held) == 1
    held[0].fulfill(json={"projects": [{"path": "artifacts/other", "name": "Other"}]})
    page.evaluate(
        "new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    playwright.expect(project_select).to_have_value(project)


def test_studio_import_remembers_and_explicitly_resumes_nested_project(preparation):  # noqa: F811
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
            page.on("pageerror", lambda error: errors.append(str(error)))

            def allow_local_preparation(route):
                if urlsplit(route.request.url).path == "/api/inspect":
                    inspections.append(route.request.url)
                if route.request.method == "POST":
                    if route.request.url == f"{base}/api/studio/projects":
                        assert route.request.post_data_json == {"project": project}
                        return route.continue_()
                    if route.request.url == f"{base}/api/studio/local-picker":
                        picks.append(route.request.post_data_json)
                        kind = route.request.post_data_json["kind"]
                        assert kind in {"project", "videos"}
                        route.fulfill(
                            json={"paths": [project] if kind == "project" else document["paths"]}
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
            with page.expect_response(f"{base}/api/studio/projects") as created:
                open_dialog.click()
            assert created.value.status == 201
            playable_project = page.get_by_label("项目", exact=True)
            playwright.expect(playable_project).to_have_value(project)
            playwright.expect(page.get_by_role("tab", name="剪辑", exact=True)).to_have_attribute(
                "aria-selected", "true"
            )
            assert not posts and picks == [{"kind": "project"}]
            with page.expect_response(f"{base}/api/prepare-media-batch") as accepted:
                page.get_by_role("button", name="添加素材", exact=True).click()
            assert accepted.value.status == 202
            dialog = page.get_by_role("dialog", name="添加素材")
            playwright.expect(dialog.get_by_text("高级选项", exact=True)).to_have_count(0)
            playwright.expect(dialog.get_by_text("部分准备完成", exact=False)).to_be_visible(
                timeout=15000
            )
            playwright.expect(dialog.get_by_label("以前导入的素材")).to_have_count(0)
            original = dialog.locator("[data-run]").evaluate_all(
                "rows => rows.map(r => r.dataset.run)"
            )
            assert len(original) == 3 and len(posts) == 1
            assert posts[0]["paths"] == document["paths"]
            batch_id = page.request.get(
                f"{base}/api/media-batches", params={"project": project}
            ).json()["batches"][0]["batchId"]
            dialog.get_by_role("button", name="关闭", exact=True).click()
            page.reload()
            page.get_by_role("tab", name="素材", exact=True).click()
            page.get_by_role("button", name="导入记录", exact=True).click()
            dialog = page.get_by_role("dialog", name="导入记录")
            batch = dialog.locator("[data-batch]")
            playwright.expect(batch).to_have_attribute("data-batch", batch_id)
            assert len(posts) == 1

            media.bad.remove(bad)
            batch.get_by_role("button", name="继续导入").click()
            playwright.expect(batch.locator('[data-preparation-state="prepared"]')).to_have_count(
                3, timeout=15000
            )
            assert original == batch.locator("[data-run]").evaluate_all(
                "rows => rows.map(r => r.dataset.run)"
            )
            assert posts[1] == {"project": project, "resume": batch_id, "timeoutSeconds": 3600}
            check_analysis_handoff(page, batch, project, original[0])
            target_run = original[-1]
            batch.locator(f'[data-run="{target_run}"]').get_by_role(
                "button", name="预览原片"
            ).click()
            playwright.expect(
                page.locator(f'section.viewer video[src*="run={target_run}"]')
            ).to_be_visible()
            playwright.expect(playable_project).to_have_value(project)
            playwright.expect(
                page.get_by_text(
                    "原片可预览。点「本机分片」按镜头切出预览片段，免费。按内容搜索需要语义分析。"
                )
            ).to_be_visible()
            page.reload()
            playwright.expect(playable_project).to_have_value(project)
            open_project.click()
            browser_dialog.get_by_role("button", name="选择项目文件夹…").click()
            playwright.expect(page.get_by_role("tab", name="剪辑", exact=True)).to_have_attribute(
                "aria-selected", "true"
            )
            check_late_startup_cannot_override_open(
                page, open_project, browser_dialog, playable_project, project
            )
            assert len(posts) == 2 and picks.count({"kind": "videos"}) == 1 and not errors, (
                posts,
                errors,
            )
            assert not inspections
        finally:
            browser.close()
