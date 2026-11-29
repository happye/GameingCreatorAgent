"""First run: a project without recordings shows a three-step guide, not a dead end."""

import threading
from urllib.parse import urlsplit

import pytest

from gamingcreator.ui.server import create_server


@pytest.mark.parametrize(
    "recordings",
    [
        None,  # a fresh install: no project at all
        [],
        [
            {
                "id": "r",
                "status": "completed",
                "completedEligible": True,
                "sourceName": "录像",
                "durationUs": 10_000_000,
                "mediaId": "first",
                "sourceSha256": "a" * 64,
            },
            {
                "id": "next",
                "status": "pending",
                "preparedPreview": True,
                "sourceName": "下一段录像",
                "durationUs": 10_000_000,
                "mediaId": "second",
                "sourceSha256": "b" * 64,
                "videoUrl": "/api/media?project=p&run=next",
            },
        ],
    ],
)
def test_empty_project_shows_first_run_guide(tmp_path, recordings):
    playwright = pytest.importorskip("playwright.sync_api")
    server = create_server("127.0.0.1", 0, tmp_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    posts = []

    def answer(route):
        path = urlsplit(route.request.url).path
        if path == "/api/studio/local-picker":
            route.fulfill(
                json={
                    "folder": "G:/GameVideos",
                    "parent": "G:/",
                    "locations": [],
                    "folders": [],
                    "videos": [],
                }
            )
            return
        if route.request.method == "POST":
            posts.append(path)
        if path == "/api/projects":
            projects = [] if recordings is None else [{"path": "p", "name": "p"}]
            route.fulfill(json={"projects": projects})
        elif path == "/api/runs":
            route.fulfill(json={"runs": recordings or []})
        elif path == "/api/creation/jobs":
            route.fulfill(json={"jobs": []})
        else:
            route.continue_()

    try:
        with playwright.sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/api/**", answer)
            page.route(
                "**/api/inspect?*",
                lambda route: route.fulfill(
                    json={
                        "runId": "r",
                        "timeline": [
                            {
                                "eventId": "e1",
                                "startUs": 1_000_000,
                                "endUs": 2_000_000,
                                "startTimecode": "00:01.000",
                                "evidenceIds": [],
                            }
                        ],
                        "evidence": [],
                        "media": {
                            "id": "first",
                            "sha256": "a" * 64,
                            "durationUs": 10_000_000,
                            "videoUrl": "/api/media?project=p&run=r",
                        },
                    }
                ),
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/studio")
            guide = page.get_by_role("note", name="第一次使用")
            if recordings:
                playwright.expect(page.get_by_text("原始录像（2 个文件）")).to_be_visible()
                playwright.expect(guide).to_have_count(0)
                page.get_by_role("button", name="片段 00:01.000", exact=True).click()
                playwright.expect(page.get_by_label("选段出点")).to_be_visible()
                playwright.expect(page.get_by_label("选段播放范围")).to_be_visible()
                page.get_by_role("button", name="下一段录像 可预览", exact=True).click()
                playwright.expect(page.get_by_label("选段出点")).to_have_count(0)
                playwright.expect(page.get_by_label("检查器", exact=True)).to_contain_text(
                    "下一段录像"
                )
            else:
                playwright.expect(guide).to_be_visible()
                if recordings is None:
                    guide.get_by_role("button", name="新建项目", exact=True).click()
                    playwright.expect(
                        page.get_by_role("dialog", name="新建剪辑项目")
                    ).to_be_visible()
                else:
                    page.get_by_role("button", name="添加素材", exact=True).click()
                    playwright.expect(page.get_by_role("dialog", name="添加素材")).to_be_visible()
            assert not posts  # the guide never sends anything
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
