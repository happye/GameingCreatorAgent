"""Studio keeps an editable campaign note without contacting a parser."""

import json
import threading
from types import SimpleNamespace

import pytest
from test_creation_jobs import service  # noqa: F401
from test_plan_reasoning_jobs import planning  # noqa: F401

from gamingcreator.cli.creation import execute_plan_creation
from gamingcreator.ui import creation_jobs, server


@pytest.fixture
def studio(planning, monkeypatch):  # noqa: F811
    pw = pytest.importorskip("playwright.sync_api")
    monkeypatch.setattr(creation_jobs, "execute_plan_creation", execute_plan_creation)

    async def runs(project):
        return {
            "runs": [
                {
                    "id": "run",
                    "status": "completed",
                    "completedEligible": True,
                    "sourceName": "规则验收录像",
                }
            ]
        }

    monkeypatch.setattr(server, "project_runs_payload", runs)
    (planning.jobs.repository / "artifacts/other").mkdir()
    (planning.jobs.repository / "artifacts/other/timeline.sqlite3").touch()
    http = server.create_server("127.0.0.1", 0, planning.jobs.repository)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            network = []
            pending = set()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on(
                "console",
                lambda message: (
                    network.append({"console": message.text}) if message.type == "error" else None
                ),
            )
            page.on("request", lambda request: pending.add(request.url))
            page.on("requestfinished", lambda request: pending.discard(request.url))
            page.on(
                "requestfailed",
                lambda request: network.append({"url": request.url, "failure": request.failure}),
            )
            page.on(
                "response",
                lambda response: (
                    network.append({"url": response.url, "status": response.status})
                    if response.status >= 400
                    else None
                ),
            )
            page.route("**/api/evidence?*", lambda route: route.fulfill(status=204))
            page.route(
                "**/api/creation/reasoning/config",
                lambda route: route.fulfill(json={"available": False}),
            )
            page.add_init_script(
                "localStorage.setItem('studio-v1', JSON.stringify({project:'artifacts/project',workspace:'edit'}))"
            )
            page.route(
                "**/api/inspect?*",
                lambda route: route.fulfill(
                    json={
                        "runId": "run",
                        "timeline": [],
                        "evidence": [],
                        "media": {"durationUs": 6000000},
                    }
                ),
            )
            try:
                page.goto(f"http://127.0.0.1:{http.server_port}/studio")
                page.get_by_role("tab", name="剪辑", exact=True).click()
            except Exception:
                try:
                    (planning.jobs.repository / "studio-bootstrap-failure.json").write_text(
                        json.dumps(
                            {
                                "url": page.url,
                                "pageErrors": errors,
                                "network": network,
                                "pending": sorted(pending),
                                "body": page.locator("body").inner_text(timeout=1000),
                            },
                            ensure_ascii=False,
                            indent=2,
                        ),
                        encoding="utf-8",
                    )
                except Exception:
                    pass  # Diagnostics must not replace the original setup exception.
                raise
            yield SimpleNamespace(page=page, expect=pw.expect, ctx=planning)
            assert not errors
            browser.close()
    finally:
        http.shutdown()
        http.server_close()
        thread.join()


def test_campaign_note_is_manual_and_restores_after_reload(studio):
    page, expect = studio.page, studio.expect
    posts = []
    page.on(
        "request", lambda request: posts.append(request.url) if request.method == "POST" else None
    )
    page.get_by_label("类型", exact=True).select_option("campaign")
    summary = page.get_by_text("活动规则备忘（可选）", exact=True)
    summary.click()
    notes = page.get_by_label("投稿前要人工核对的事项")
    notes.fill("核对音乐授权和必带话题")
    expect(page.get_by_role("button", name="解析规则")).to_have_count(0)
    expect(page.locator('input[type="file"]')).to_have_count(0)
    page.reload()
    expect(page.get_by_label("类型", exact=True)).to_have_value("campaign")
    summary.click()
    expect(notes).to_have_value("核对音乐授权和必带话题")
    assert not any("/activity-rules" in url or "/reasoning" in url for url in posts)

    page.get_by_label("游戏", exact=True).fill("本机测试")
    page.get_by_label("秒数", exact=True).fill("6")
    page.locator(".brief .runs input[type=checkbox]").check()
    page.get_by_role("button", name="预览剪辑方案").click()
    memo = page.get_by_label("待选方案", exact=True).get_by_label("方案活动备忘")
    expect(memo).to_contain_text("核对音乐授权和必带话题")
    notes.fill("下一次投稿的新备忘")
    page.reload()
    expect(memo).to_contain_text("核对音乐授权和必带话题")
    expect(memo).not_to_contain_text("下一次投稿")
    assert not any("/activity-rules" in url or "/reasoning" in url for url in posts)
