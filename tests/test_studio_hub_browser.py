"""Palette handoffs with real local plans. No provider requests are allowed."""

from test_studio_planning_browser import planning, service, studio  # noqa: F401
from test_studio_works_browser import new_work


def palette(page, text):
    page.keyboard.press("Control+k")
    command = page.get_by_label("命令输入", exact=True)
    command.fill(text)
    return command


def test_hub_reveals_search_brief_and_inspector(studio):  # noqa: F811
    page, expect = studio.page, studio.expect
    page.get_by_title("显示或隐藏素材箱").click()
    page.get_by_title("显示或隐藏检查器").click()
    page.get_by_role("tab", name="总览", exact=True).click()
    expect(page.locator(".cap")).to_have_count(49)
    funnel = page.get_by_role("region", name="创作漏斗")
    expect(funnel).to_contain_text("已保存发布信息")
    expect(funnel).not_to_contain_text("已发布")
    palette(page, "P054").press("Enter")
    expect(page.locator("#script-first")).to_be_focused()
    palette(page, "P053").press("Enter")
    expect(page.locator("#crosscut-open")).to_be_focused()
    page.get_by_role("tab", name="总览", exact=True).click()
    expect(page.get_by_role("region", name="项目概况")).to_contain_text("1 项仅命令行")
    page.locator('[data-capability="P017"] button').click()
    mode = page.get_by_label("搜索方式", exact=True)
    expect(mode).to_have_value("detail")
    expect(mode).to_be_focused()
    palette(page, "P014").press("Enter")
    expect(mode).to_have_value("sentence")
    expect(page.get_by_label("搜索片段", exact=True)).to_be_focused()
    command = palette(page, "找二段跳接空中攻击")
    command.evaluate("""el => el.dispatchEvent(new KeyboardEvent('keydown',
        {key:'Enter', isComposing:true, bubbles:true}))""")
    expect(command).to_be_visible()
    command.press("Enter")
    expect(page.get_by_label("搜索片段", exact=True)).to_have_value("找二段跳接空中攻击")
    palette(page, "一句话需求").press("Enter")
    expect(page.get_by_label("一句话需求", exact=True)).to_be_focused()
    palette(page, "P025").press("Enter")
    expect(page.get_by_role("tab", name="声音", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    expect(page.get_by_label("旁白稿来源")).to_be_visible()
    palette(page, "字幕").press("Enter")
    expect(page.locator(".subtitle-choice")).to_be_focused()
    palette(page, "P012").press("Enter")
    highlight = page.get_by_label("逐词高亮预览", exact=True)
    if page.locator(".subtitle-choice").input_value() == "none":
        expect(page.locator(".topbar .status")).to_contain_text("先选择导出字幕")
        expect(page.locator(".subtitle-choice")).to_be_focused()
    else:
        expect(highlight).to_be_focused()
    palette(page, "P020").press("Enter")
    expect(page.get_by_label("类型", exact=True)).to_be_focused()
    expect(page.locator(".topbar .status")).to_contain_text("活动投稿")
    page.get_by_label("类型", exact=True).select_option("campaign")
    palette(page, "P020").press("Enter")
    expect(page.locator(".campaign-notes")).to_be_focused()
    expect(page.locator(".topbar .status")).not_to_contain_text("活动投稿")
    for number in ("P052", "P008"):
        palette(page, number).press("Enter")
        batch = page.get_by_role("dialog", name="批量分析")
        expect(batch).to_be_visible()
        batch.get_by_role("button", name="关闭", exact=True).click()
    palette(page, "P039").press("Enter")
    expect(page.locator(".palette-route")).to_contain_text("scripts/build-app.ps1")
    page.keyboard.press("Escape")
    assert not studio.ctx.transport.calls


def test_hub_and_palette_reveal_material_tools(studio):  # noqa: F811
    page, expect = studio.page, studio.expect
    page.get_by_title("显示或隐藏素材箱").click()
    page.get_by_title("显示或隐藏检查器").click()
    for cap, selector in (("C-INV", ".source-inventory"), ("C-STAT", ".saved-observations")):
        page.get_by_role("tab", name="总览", exact=True).click()
        card = page.locator(f'[data-capability="{cap}"]')
        if cap == "C-STAT":
            expect(card.locator(".cap-cli")).to_contain_text(
                "prepare-static-observation-generation"
            )
        card.get_by_role("button", name="打开").click()
        summary = page.locator(f"{selector} > summary")
        expect(summary).to_be_focused()
        page.get_by_role("tab", name="总览", exact=True).click()
        palette(page, cap).press("Enter")
        expect(summary).to_be_focused()
    assert not studio.ctx.transport.calls


def test_palette_offers_local_preview_without_sending_or_applying(studio):  # noqa: F811
    page, expect = studio.page, studio.expect
    page.get_by_label("创作助手模式").select_option("ai")
    local = page.get_by_label("一句话修改镜头", exact=True)
    palette(page, "删掉第2个镜头").press("Enter")
    expect(local).to_have_value("删掉第2个镜头")
    expect(local).to_be_focused()
    expect(page.get_by_text("方案原样", exact=True)).to_be_visible()
    page.get_by_role("button", name="预览改动", exact=True).click()
    expect(page.locator(".assistant")).to_contain_text("将会")
    page.locator(".assistant").get_by_role("button", name="取消", exact=True).click()
    palette(page, "删掉第6个镜头").press("Enter")
    expect(local).to_have_value("删掉第6个镜头")
    page.get_by_role("button", name="预览改动", exact=True).click()
    expect(page.locator(".assistant")).to_contain_text("没有改动")
    palette(page, "再来一个思路")
    page.get_by_role("option", name="填入 AI 创作对话").click()
    expect(page.get_by_label("创作对话需求")).to_have_value("再来一个思路")
    assert not studio.ctx.transport.calls


def test_unbound_command_needs_consent_after_work_switch(studio):  # noqa: F811
    page, expect = studio.page, studio.expect
    new_work(studio)
    expect(page.locator(".plan")).to_have_count(0)
    palette(page, "删掉第2个镜头").press("Enter")
    notice = page.locator(".hub-draft")
    expect(notice).to_contain_text("删掉第2个镜头")
    page.evaluate("Date.now = ((now) => () => now() + 20000)(Date.now)")
    page.get_by_label("当前作品").select_option("")
    local = page.get_by_label("一句话修改镜头", exact=True)
    expect(local).to_be_enabled()
    expect(local).to_have_value("")
    expect(notice).to_be_visible()
    notice.get_by_text("填入当前方案").click()
    expect(local).to_have_value("删掉第2个镜头")
    expect(notice).to_have_count(0)
    new_work(studio)
    expect(local).to_have_value("")
    palette(page, "整体放慢").press("Enter")
    notice.get_by_text("取消预填").click()
    expect(notice).to_have_count(0)
    assert not studio.ctx.transport.calls


def test_failed_render_opens_original_plan_without_retry(studio, monkeypatch):  # noqa: F811
    from test_creation_jobs import finish

    from gamingcreator.ui import creation_jobs

    async def offline(*args, **kwargs):
        raise ValueError("offline renderer")

    monkeypatch.setattr(creation_jobs, "execute_render_creation", offline)
    page, expect, ctx = studio.page, studio.expect, studio.ctx
    plan_id = ctx.jobs.get(ctx.root)["plans"][0]["id"]
    failed = ctx.jobs.submit(
        "render",
        {
            "requestId": "d" * 32,
            "planJobId": ctx.root,
            "planId": plan_id,
            "width": 64,
            "height": 48,
        },
    )["jobId"]
    assert finish(ctx.jobs, failed)["status"] == "failed"
    posts = []
    page.on("request", lambda req: posts.append(req.url) if req.method == "POST" else None)
    page.goto(f"{page.url}?project=artifacts%2Fproject&job={failed}")
    page.get_by_title("查看需要你处理的事项").click()
    item = page.locator(".inbox-item").filter(has_text=failed[:8])
    expect(item).to_contain_text(ctx.root[:8])
    with page.expect_response(lambda response: response.url.endswith("/jobs/" + ctx.root)):
        item.get_by_role("button", name="去处理").click()
    expect(page.locator(".timeline .clip")).to_have_count(2)
    assert not posts and not ctx.transport.calls
    assert f"job={ctx.root}" in page.url
    page.reload()
    expect(page.locator(".timeline .clip")).to_have_count(2)
    path = ctx.jobs.directory(failed) / "request.json"
    original = ctx.jobs.read(path)
    ctx.jobs.save(path, {**original, "parentReceiptSha256": "0" * 64})
    page.reload()
    page.get_by_title("查看需要你处理的事项").click()
    expect(item).to_contain_text("没有可核对的原版本")
    expect(item.get_by_role("button")).to_have_count(0)
    assert not posts
