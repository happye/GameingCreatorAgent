"""AI preview uses real Studio HTTP and fake paid transport; never a real model."""

import json
from decimal import Decimal

import pytest
from test_creation_jobs import service  # noqa: F401
from test_creation_reasoning_service import Transport
from test_narration_jobs import engine  # noqa: F401
from test_studio_narration_tools_browser import import_txt_draft, studio_plan  # noqa: F401

from gamingcreator.application import ai_budget
from gamingcreator.ui import creation_reasoning_service, server
from gamingcreator.ui.creation_reasoning_service import CreationReasoningService


class NarrationTransport(Transport):
    async def post(self, payload, timeout_seconds):
        frozen = json.loads(payload["messages"][-1]["content"])
        clip = next(c for c in frozen["snapshot"]["clips"] if c["scriptDraft"].strip())
        self.content = {
            "schemaVersion": "narration-understanding-v1",
            "snapshotFingerprint": frozen["snapshotFingerprint"],
            "lines": [
                {
                    "clipId": clip["clipId"],
                    "text": "一起出发。",
                    "observationQuote": clip["scriptDraft"][:20],
                    "knowledgeUses": (
                        [
                            {
                                "entryId": frozen["snapshot"]["knowledge"][0]["entryId"],
                                "quote": "等待恢复",
                            }
                        ]
                        if frozen["snapshot"]["knowledge"]
                        else []
                    ),
                }
            ],
        }
        return await super().post(payload, timeout_seconds)


@pytest.fixture
def ai_setup(monkeypatch):
    monkeypatch.setattr(
        creation_reasoning_service,
        "planning_knowledge",
        lambda *args: [
            {
                "entryId": "e" * 64,
                "text": "能量等待恢复",
                "title": "角色手册",
                "source": {"label": "登记出处"},
            }
        ],
    )
    transport = NarrationTransport({})
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-never-sent")
    monkeypatch.setattr(
        server,
        "CreationReasoningService",
        lambda jobs, **kw: CreationReasoningService(jobs, transport=transport, **kw),
    )
    return transport


@pytest.fixture
def ai_studio(ai_setup, studio_plan):  # noqa: F811
    # The shared offline fixture forces unavailable. This suite uses its own fake transport.
    studio_plan.page.unroute("**/api/creation/reasoning/config")
    return studio_plan, ai_setup


def test_ai_preview_adopt_then_local_voice(ai_studio):
    studio, transport = ai_studio
    page, expect = studio.page, studio.expect
    page.get_by_role("button", name="AI 编写", exact=True).click()
    expect(page.get_by_role("button", name="填入旁白稿", exact=True)).to_be_visible()
    expect(page.get_by_label("AI旁白预览")).to_contain_text("角色手册 · 登记出处 · eeeeeeee")
    preview = page.get_by_label("AI旁白预览")
    preview.get_by_role("button", name="核对原文", exact=True).click()
    expect(preview).to_contain_text("本机未找到引用版本")
    expect(preview).to_contain_text("等待恢复")
    expect(page.get_by_role("textbox", name="旁白稿", exact=True)).to_have_count(0)
    page.get_by_role("button", name="填入旁白稿", exact=True).click()
    expect(page.get_by_role("textbox", name="旁白稿", exact=True)).to_have_value("一起出发。")
    expect(page.get_by_label("旁白知识引用")).to_contain_text("角色手册 · 登记出处 · eeeeeeee")
    page.get_by_role("button", name="合成旁白", exact=True).click()
    expect(page.get_by_role("button", name="编辑旁白文字", exact=True)).to_be_visible(timeout=30000)
    assert len(transport.calls) == 1


def test_read_only_ai_draft_citations_survive_edits_and_reload(ai_studio):
    studio, transport = ai_studio
    page, expect = studio.page, studio.expect
    page.get_by_role("button", name="AI 编写", exact=True).click()
    page.get_by_role("button", name="填入旁白稿", exact=True).click()
    box = page.get_by_role("textbox", name="旁白稿", exact=True)
    box.fill("保留我的修改。")
    saved = page.evaluate("""() => Object.entries(localStorage)
        .find(([key]) => key.startsWith('studio-narration-draft-v1:'))[1]""")
    assert "等待恢复" not in saved and "角色手册" not in saved
    assert len(json.loads(saved)["origin"]["preparedHash"]) == 64
    actions = []
    page.on(
        "request",
        lambda r: (
            actions.append(r.post_data_json["action"])
            if r.url.endswith("/api/creation/reasoning") and r.method == "POST"
            else None
        ),
    )
    page.reload()
    page.get_by_role("tab", name="声音", exact=True).click()
    expect(box).to_have_value("保留我的修改。")
    recover = page.get_by_role("button", name="核对起草引用（只读）")
    expect(recover).to_be_visible()
    assert not actions
    recover.click()
    expect(page.get_by_label("旁白知识引用")).to_contain_text("角色手册")
    expect(page.get_by_label("起草镜头引用")).to_contain_text("fact 0")
    expect(page.get_by_text("起草时参考资料，正文已编辑，请核对", exact=True)).to_be_visible()
    expect(box).to_have_value("保留我的修改。")
    assert actions == ["result"]
    assert len(transport.calls) == 1


@pytest.mark.parametrize("failure", ["lost", "400"])
def test_send_error_recovers_read_only(ai_studio, failure):
    studio, transport = ai_studio
    page, expect = studio.page, studio.expect

    actions = []

    def lose(route):
        body = route.request.post_data_json
        actions.append(body["action"])
        if body.get("action") != "execute_budget":
            return route.continue_()
        route.fetch()
        if failure == "lost":
            route.abort()
        else:
            route.fulfill(status=400, json={"error": "response lost after send"})

    page.route("**/api/creation/reasoning", lose)
    page.get_by_role("button", name="AI 编写", exact=True).click()
    recover = page.get_by_role("button", name="读取上次 AI 旁白结果（不重新调用）")
    expect(recover).to_be_enabled()
    recover.click()
    expect(page.get_by_role("button", name="填入旁白稿", exact=True)).to_be_visible()
    page.get_by_role("button", name="填入旁白稿", exact=True).click()
    expect(page.get_by_role("textbox", name="旁白稿", exact=True)).to_have_value("一起出发。")
    assert actions == ["prepare_narration", "execute_budget", "result"]
    assert len(transport.calls) == 1


def test_user_edit_invalidates_preview(ai_studio):
    studio, _ = ai_studio
    page, expect = studio.page, studio.expect
    page.get_by_role("button", name="AI 编写", exact=True).click()
    adopt = page.get_by_role("button", name="填入旁白稿", exact=True)
    expect(adopt).to_be_visible()
    page.get_by_role("tab", name="素材", exact=True).click()
    page.get_by_role("tab", name="剪辑", exact=True).click()
    expect(adopt).to_be_visible()
    import_txt_draft(page, "我的新文字")
    expect(page.get_by_role("button", name="填入旁白稿", exact=True)).to_have_count(0)
    expect(page.get_by_role("textbox", name="旁白稿", exact=True)).to_have_value("我的新文字")


@pytest.mark.parametrize("unavailable", [True, False])
def test_unconfigured_or_over_budget_uses_template(ai_studio, monkeypatch, unavailable):
    studio, transport = ai_studio
    page, expect = studio.page, studio.expect
    if unavailable:
        monkeypatch.delenv("DEEPSEEK_API_KEY")
    else:
        monkeypatch.setattr(ai_budget, "MONTHLY_CAP_CNY", Decimal(0))
    page.get_by_role("button", name="AI 编写", exact=True).click()
    if not unavailable:
        page.get_by_role("button", name="使用规则模板旁白", exact=True).click()
    expect(page.get_by_role("textbox", name="旁白稿", exact=True)).to_be_visible()
    assert not transport.calls


def test_switch_plan_discards_old_ai_preview(ai_studio):
    studio, transport = ai_studio
    page, expect = studio.page, studio.expect
    page.get_by_role("button", name="AI 编写", exact=True).click()
    expect(page.get_by_role("button", name="填入旁白稿", exact=True)).to_be_visible()
    other = page.locator('.plan:not([aria-current="true"])').first
    expect(other).to_be_visible()
    other.click()
    expect(page.get_by_role("button", name="填入旁白稿", exact=True)).to_have_count(0)
    expect(page.get_by_role("textbox", name="旁白稿", exact=True)).to_have_count(0)
    assert len(transport.calls) == 1


def test_command_preview_blocks_prepare_and_discards_ai_preview(ai_studio):
    studio, transport = ai_studio
    page, expect = studio.page, studio.expect
    page.get_by_role("button", name="AI 编写", exact=True).click()
    expect(page.get_by_role("button", name="填入旁白稿", exact=True)).to_be_visible()
    page.get_by_label("一句话修改镜头").fill("第1个镜头慢放")
    page.get_by_role("button", name="预览改动", exact=True).click()
    expect(page.get_by_label("版本保存状态")).to_contain_text("请先应用或取消")
    expect(page.get_by_role("button", name="AI 编写", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="填入旁白稿", exact=True)).to_have_count(0)
    assert len(transport.calls) == 1


def test_switch_work_discards_old_ai_preview(ai_studio):
    studio, transport = ai_studio
    page, expect = studio.page, studio.expect
    page.get_by_role("button", name="AI 编写", exact=True).click()
    expect(page.get_by_role("button", name="填入旁白稿", exact=True)).to_be_visible()
    page.get_by_role("button", name="新建作品", exact=True).click()
    expect(page.get_by_label("当前作品")).not_to_have_value("")
    expect(page.get_by_role("button", name="填入旁白稿", exact=True)).to_have_count(0)
    assert len(transport.calls) == 1


def test_edit_during_template_fallback_releases_busy_without_overwriting(ai_studio):
    studio, _ = ai_studio
    page, expect = studio.page, studio.expect
    page.get_by_role("button", name="AI 编写", exact=True).click()
    page.get_by_role("button", name="填入旁白稿", exact=True).click()
    page.evaluate("""() => {
        const original = window.fetch;
        window.templateGate = [];
        window.fetch = (url, options) => String(url).includes('/narration-script')
            ? new Promise(resolve => templateGate.push(resolve)) : original(url, options);
    }""")
    fallback = page.get_by_role("button", name="使用规则模板旁白", exact=True)
    fallback.click()
    page.wait_for_function("() => window.templateGate.length === 1")
    expect(fallback).to_be_disabled()
    page.get_by_role("textbox", name="旁白稿", exact=True).fill("我的保留文字")
    page.evaluate("""() => templateGate[0](new Response(JSON.stringify({
        text: '迟到模板', citations: [], charactersPerSecond: 3.5
    }), {status: 200, headers: {'Content-Type': 'application/json'}}))""")
    expect(fallback).to_be_enabled()
    expect(page.get_by_role("textbox", name="旁白稿", exact=True)).to_have_value("我的保留文字")
    page.get_by_role("button", name="合成旁白", exact=True).click()
    expect(page.get_by_role("button", name="编辑旁白文字", exact=True)).to_be_visible(timeout=30000)
    expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_enabled()
