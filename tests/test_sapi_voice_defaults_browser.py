"""The three editors choose a free voice by language, not by its display name."""

import pytest
from test_narration_browser import open_editor, workspace
from test_narration_jobs import engine as engine
from test_studio_crosscut_browser import crosscut_media as crosscut_media
from test_studio_crosscut_browser import playwright
from test_studio_narration_tools_browser import import_txt_draft
from test_studio_narration_tools_browser import service as service
from test_studio_narration_tools_browser import studio_plan as studio_plan
from test_studio_script_first_browser import script_first as script_first

pytestmark = pytest.mark.browser
EN = {"voiceId": "en", "language": "409", "description": "English", "paid": False}
ZH = {"voiceId": "zh", "language": "409; 0804 ", "description": "Multi", "paid": False}
SAMPLE = [
    dict(EN, voiceId="cosyvoice:paid", paid=True, language="804", available=True),
    dict(EN, voiceId="cosyvoice:invalid", paid=False, language="804"),
    dict(EN, voiceId="missing", available=False, language="zh-CN"),
    EN,
    dict(EN, voiceId="other", language="1804", description="中文 Chinese"),
    ZH,
]


def test_legacy_voice_label_and_local_only():
    with workspace(voices=SAMPLE) as (pw, page, posts):
        open_editor(pw, page)
        select = page.locator("#narration-voice")
        pw.expect(select).to_have_value("zh")
        pw.expect(select.locator("option")).to_have_count(3)
        pw.expect(select.locator('option[value="zh"]')).to_have_text(
            "Multi · 英语（美国）/中文（简体）"
        )
        assert not posts


def test_script_default_skips_unavailable_and_paid(script_first):
    page, _, posts, _ = script_first
    data = {"voices": SAMPLE, "defaultVoiceId": "cosyvoice:paid"}
    page.route("**/api/creation/voices", lambda route: route.fulfill(json=data))
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面", exact=True)
    select = dialog.get_by_role("combobox", name="免费本机音色")
    playwright.expect(select).to_have_value("zh")
    select.select_option("en")
    playwright.expect(select).to_have_value("en")
    assert not posts


def test_audio_refresh_respects_explicit_english(studio_plan):
    page, expect = studio_plan.page, studio_plan.expect
    data = {"voices": SAMPLE, "defaultVoiceId": "missing"}
    page.route("**/api/creation/voices", lambda route: route.fulfill(json=data))
    import_txt_draft(page, "我的稿件")
    before = list(studio_plan.posts)
    refresh = page.get_by_role("button", name="重新检测本机音色", exact=True)
    select = page.locator("select.local-voice")
    refresh.click()
    expect(select).to_have_value("zh")
    select.select_option("en")
    page.reload()
    page.get_by_role("tab", name="声音", exact=True).click()
    expect(select).to_have_value("en")
    assert studio_plan.posts == before
