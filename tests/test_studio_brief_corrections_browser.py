"""Local edits reach the actual planner without a remote provider or rewriting old work."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_brief_reasoning import answer
from test_creation_reasoning_service import Transport
from test_detail_inspection import refuse_sends
from test_inspection_http import workspace
from test_preview_clock_align_browser import seed_playable_project

from gamingcreator.ui import server
from gamingcreator.ui.creation_reasoning_service import CreationReasoningService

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


@pytest.mark.parametrize(
    ("sentence", "requested", "excluded", "conflict", "add_second", "edited", "expected"),
    [
        (
            "做4秒攻略，发抖音和B站，不发快手。",
            ["douyin", "bilibili"],
            ["kuaishou"],
            False,
            False,
            "kuaishou",
            ["douyin", "bilibili"],
        ),
        ("做4秒攻略，这期不发B站，其他先不定。", [], ["bilibili"], False, False, None, ["douyin"]),
        ("做4秒攻略，这期不发B站。", [], ["bilibili"], False, True, None, ["douyin"]),
        ("做4秒攻略，发B站或者抖音，平台之后决定。", [], [], True, False, None, None),
        ("做4秒攻略，重点讲如何连击。", [], [], False, True, None, ["bilibili", "douyin"]),
    ],
    ids=[
        "ordered-replacement",
        "reject-only-choice",
        "remove-when-another-remains",
        "alternative",
        "unchanged",
    ],
)
def test_model_platform_intent_reaches_the_actual_studio_plan(
    tmp_path,
    monkeypatch,
    sentence,
    requested,
    excluded,
    conflict,
    add_second,
    edited,
    expected,
):
    class BriefTransport(Transport):
        async def post(self, payload, timeout_seconds):
            intake = json.loads(payload["messages"][-1]["content"])
            assert intake["snapshot"]["sentence"] == sentence
            self.content = answer(
                SimpleNamespace(fingerprint=intake["snapshotFingerprint"]),
                game=None,
                audience=None,
                contentType="guide",
                targetDurationSeconds=4,
                mandatoryTopics=[],
                platforms=requested,
                excludedPlatforms=excluded,
                platformConflict=conflict,
            )
            return await super().post(payload, timeout_seconds)

    transport = BriefTransport(None)
    seed_playable_project(tmp_path)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-never-sent")
    monkeypatch.setattr(
        server,
        "CreationReasoningService",
        lambda jobs, **kw: CreationReasoningService(jobs, transport=transport, **kw),
    )
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            posts = []
            page.on("request", lambda req: posts.append(req.url) if req.method == "POST" else None)
            page.goto(base + "/studio")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            page.locator(".brief .runs input[type=checkbox]").first.check()
            page.get_by_label("游戏", exact=True).fill("合成测试")
            field = page.get_by_label("平台", exact=True)
            if edited:
                field.select_option(edited)
            if add_second:
                page.get_by_text("同时出包的平台", exact=True).click()
                page.get_by_role("checkbox", name="抖音", exact=True).check()

            page.get_by_text("创作目标、受众和内容要求", exact=True).click()
            audience = page.get_by_label("受众", exact=True)
            audience.fill("保留我的编辑")
            page.get_by_label("一句话需求", exact=True).fill(sentence)
            pw.expect(page.get_by_text("预算内自动调用", exact=False)).to_be_visible()
            page.get_by_role("button", name="解析", exact=True).click()
            pw.expect(page.get_by_role("status", name="一句话需求状态")).to_contain_text("AI 理解")
            fill = page.get_by_role("button", name="填入需求", exact=True)
            pw.expect(field).to_have_value(edited or "bilibili")  # No automatic draft writes.
            assert all(url.endswith("/api/creation/reasoning") for url in posts)
            if conflict:
                pw.expect(page.get_by_role("alert")).to_contain_text("请明确要发的平台")
                pw.expect(fill).to_be_disabled()
                assert len(transport.calls) == 1 and expected is None
                return
            if excluded == ["bilibili"] and not add_second:
                pw.expect(page.get_by_role("alert")).to_contain_text("明确不发：B站")
                pw.expect(fill).to_be_disabled()
                field.select_option("douyin")  # Existing manual control; no new model call.

            fill.click()
            assert expected
            pw.expect(field).to_have_value(expected[0])
            pw.expect(audience).to_have_value("保留我的编辑")
            page.reload()
            page.get_by_role("tab", name="剪辑", exact=True).click()
            pw.expect(field).to_have_value(expected[0])
            with page.expect_response("**/api/creation/plans") as response:
                page.get_by_role("button", name="预览剪辑方案").click()
            assert response.value.request.post_data_json["brief"]["platforms"] == expected
            job_id = response.value.json()["jobId"]
            pw.expect(page.get_by_label("待选方案", exact=True)).to_be_visible()
            job = page.request.get(base + "/api/creation/jobs/" + job_id).json()
            assert job["status"] == "completed"
            assert job["brief"]["platforms"] == expected
            assert job["brief"]["audience"] == "保留我的编辑"
            assert len(transport.calls) == 1
        finally:
            browser.close()


def apply(page, sentence, parse, fill, text):
    sentence.fill(text)
    with page.expect_response("**/api/creation/brief-sentence"):
        parse.click()
    fill.click()
