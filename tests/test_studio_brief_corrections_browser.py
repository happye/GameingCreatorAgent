"""Local edits reach the actual planner without a remote provider or rewriting old work."""

from uuid import uuid4

import pytest
from test_detail_inspection import refuse_sends
from test_inspection_http import workspace
from test_preview_clock_align_browser import seed_playable_project

pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def test_corrections_reach_stored_plan_and_conflicts_never_start_jobs(tmp_path, monkeypatch):
    refuse_sends(monkeypatch)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    seed_playable_project(tmp_path)
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(5000)
            posts = []
            page.on("request", lambda req: posts.append(req.url) if req.method == "POST" else None)
            page.goto(base + "/studio")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            page.locator(".brief .runs input[type=checkbox]").first.check()
            page.get_by_label("游戏", exact=True).fill("合成测试")
            duration = page.get_by_label("秒数", exact=True)
            duration.fill("45")
            sentence = page.get_by_label("一句话需求", exact=True)
            parse = page.get_by_role("button", name="解析", exact=True)
            fill = page.get_by_role("button", name="填入需求", exact=True)
            apply(page, sentence, parse, fill, "要有Boss和白色，排除连击和加载")
            apply(
                page,
                sentence,
                parse,
                fill,
                "保留开头旁白，把失败和最后一次成功交叉剪在一起，第二段短两秒",
            )
            pw.expect(duration).to_have_value("45")
            apply(page, sentence, parse, fill, "不要做攻略，要做高光，发B站")
            pw.expect(
                page.locator('#studio-brief-fields select[name="contentType"]')
            ).to_have_value("highlight")
            apply(
                page,
                sentence,
                parse,
                fill,
                "不要发抖音和快手，只发B站，别放剧情，不要boss，要有连击",
            )
            page.reload()
            page.get_by_role("tab", name="剪辑", exact=True).click()
            page.locator(".brief-details summary").click()
            must = page.get_by_label("必讲内容", exact=True)
            avoid = page.get_by_label("避开内容", exact=True)
            pw.expect(must).to_have_value("白色, 连击")
            pw.expect(avoid).to_have_value("加载, 剧情, boss")
            sentence.fill("要有Boss，排除BOSS")
            parse.click()
            pw.expect(page.get_by_role("alert")).to_contain_text("同时要求必讲和避开")
            pw.expect(fill).to_be_disabled()
            sentence.fill("发B站或抖音")
            parse.click()
            pw.expect(page.get_by_role("alert")).to_contain_text("请明确要发的平台")
            pw.expect(fill).to_be_disabled()
            preview = page.get_by_role("button", name="预览剪辑方案")
            must.fill("白色、BOSS")
            preview.click()
            pw.expect(page.get_by_text("必讲内容和避开内容重复：BOSS", exact=False)).to_be_visible()
            assert all(url.endswith("/api/creation/brief-sentence") for url in posts)
            must.fill("白色、连击")
            with page.expect_response("**/api/creation/plans") as response:
                preview.click()
            submitted = response.value.request.post_data_json
            job_id = response.value.json()["jobId"]
            pw.expect(page.get_by_label("待选方案", exact=True)).to_be_visible()
            job = page.request.get(base + "/api/creation/jobs/" + job_id).json()
            assert job["status"] == "completed"
            assert job["brief"] == submitted["brief"]
            assert job["brief"]["mandatoryTopics"] == ["白色", "连击"]
            assert job["brief"]["exclude"] == ["加载", "剧情", "boss"]
            assert job["brief"]["targetDuration"] == 45
            assert job["brief"]["platforms"] == ["bilibili"]
            assert job["plans"] and not any(
                "boss" in gap.lower() for plan in job["plans"] for gap in plan["gaps"]
            )
            submitted["brief"]["mandatoryTopics"].append(" BOSS ")
            submitted["requestId"] = uuid4().hex
            rejected = page.request.post(
                base + "/api/creation/plans", data=submitted, headers={"Origin": base}
            )
            assert rejected.status == 400 and "必讲内容和避开内容重复" in rejected.json()["message"]
        finally:
            browser.close()


def apply(page, sentence, parse, fill, text):
    sentence.fill(text)
    with page.expect_response("**/api/creation/brief-sentence"):
        parse.click()
    fill.click()
