"""Knowledge can be sourced and attributed before a user creates a plan."""

import pytest
from test_inspection_http import workspace
from test_preview_clock_align_browser import seed_playable_project

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def _check_brief_knowledge(page, panel, game):
    expect = playwright.expect
    edit = page.get_by_role("tab", name="剪辑", exact=True)
    edit.click()
    name = page.locator('#studio-brief-fields input[name="game"]')
    name.fill("已有草稿")
    page.get_by_role("tab", name="素材", exact=True).click()
    game.fill("尚未确认的其他游戏")
    panel.get_by_role("button", name="去剪辑核对「解谜测试」的资料").click()
    expect(name).to_have_value("已有草稿")
    adopt = page.get_by_role("button", name="使用素材页游戏「解谜测试」")
    expect(adopt).to_be_focused()
    adopt.click()
    expect(name).to_have_value("解谜测试")
    page.locator(".brief-details > summary").click()
    topics = page.locator('#studio-brief-fields input[name="mandatoryTopics"]')
    topics.fill("三个机关")
    lookup = page.locator(".brief-knowledge")
    lookup.locator("> summary").click()
    preview = lookup.get_by_role("button", name="查看匹配资料")
    preview.click()
    expect(lookup).to_contain_text("可参考 1 条")
    lookup.get_by_text("补丁 1.1", exact=True).click()
    expect(lookup).to_contain_text("解开三个机关")
    expect(lookup).to_contain_text("开发者日志第九期")
    page.route("**/api/knowledge?citation=*", lambda route: route.abort(), times=1)
    lookup.get_by_role("button", name="核对原文", exact=True).click()
    expect(lookup).to_contain_text("核对失败")
    lookup.get_by_role("button", name="重新核对原文", exact=True).click()
    expect(lookup).to_contain_text("摘录与引用版本逐字一致")
    lookup.get_by_text("引用时的全文", exact=False).click()
    expect(lookup.locator("mark")).to_contain_text("解开三个机关")
    topics.fill("不存在的地名")
    expect(lookup).not_to_contain_text("开发者日志第九期")
    preview.click()
    expect(lookup).to_contain_text("没有匹配资料")
    page.get_by_role("tab", name="素材", exact=True).click()


def test_asset_knowledge_without_plan_keeps_game_and_citation(tmp_path):
    seed_playable_project(tmp_path)
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            posts = []
            page.on(
                "request",
                lambda request: posts.append(request.url) if request.method == "POST" else None,
            )
            page.goto(f"{base}/studio")
            page.keyboard.press("Control+k")
            command = page.get_by_label("命令输入", exact=True)
            command.fill("P018")
            command.press("Enter")
            panel = page.locator(".asset-knowledge")
            game = panel.get_by_label("知识库游戏名")
            playwright.expect(game).to_be_focused()
            game.fill("解谜测试")
            panel.get_by_role("button", name="打开知识库").click()
            panel.get_by_label("知识标题").fill("补丁 1.1")
            panel.get_by_label("知识正文").fill("解开三个机关后才会亮灯。")
            panel.get_by_label("知识来源说明").fill("开发者日志第九期")
            panel.get_by_role("button", name="保存知识", exact=True).click()
            playwright.expect(panel.get_by_label("知识保存状态")).to_contain_text("已保存")
            panel.get_by_role("button", name="查看全文").click()
            page.evaluate("navigator.clipboard.writeText = async text => {window.cited = text}")
            panel.get_by_role("button", name="复制带出处的正文").click()
            text = page.evaluate("window.cited")
            for part in ("解开三个机关", "解谜测试", "补丁 1.1", "开发者日志第九期", "版本 "):
                assert part in text
            _check_brief_knowledge(page, panel, game)
            game.fill("另一个游戏")
            page.once("dialog", lambda dialog: dialog.accept())
            panel.get_by_role("button", name="切换知识库").click()
            panel.get_by_role("button", name="查找", exact=True).click()
            playwright.expect(panel.get_by_label("知识查找状态")).to_contain_text("没有匹配")
            playwright.expect(panel).not_to_contain_text("开发者日志第九期")
            assert posts == [f"{base}/api/knowledge"]
        finally:
            browser.close()
