"""Saved Studio versions protect selected content during local edits."""

# ruff: noqa: F811

from urllib.parse import urljoin

import pytest
from test_creation_jobs import service  # noqa: F401
from test_narration_jobs import engine  # noqa: F401
from test_studio_audio_graph_browser import studio_audio  # noqa: F401
from test_studio_caption_editor_browser import save_captions, select_shot
from test_studio_narration_pointer_save_browser import _ffprobe

expect = pytest.importorskip("playwright.sync_api").expect
pytestmark = pytest.mark.browser


def _editor(page, job_id, plan_id):
    response = page.request.get(
        urljoin(page.url, f"/api/creation/jobs/{job_id}/edit"), params={"planId": plan_id}
    )
    assert response.ok, response.text()
    return response.json()


def _save_version(page, save, status, clean):
    with page.expect_response(
        lambda response: (
            response.request.method == "POST" and response.url.endswith("/api/creation/revisions")
        )
    ) as saved:
        save.click()
    assert saved.value.ok, saved.value.text()
    expect(status).to_have_text(clean, timeout=30_000)
    return saved.value.json()["jobId"], saved.value.request.post_data_json


def _export(page, tmp_path, child):
    with page.expect_request("**/api/creation/renders") as request:
        page.get_by_role("button", name="导出成片", exact=True).click()
    assert request.value.post_data_json["revisionJobId"] == child
    with page.expect_download(timeout=60_000) as pending:
        page.locator('a[download$=".mp4"]').click(timeout=60_000)
    dest = tmp_path / "protected.mp4"
    pending.value.save_as(dest)
    assert {"video", "audio"} <= {row["codec_type"] for row in _ffprobe(dest)["streams"]}


def test_protect_first_shot_and_narration_while_editing_second_shot(studio_audio, tmp_path):
    page = studio_audio
    status = page.get_by_role("status", name="版本保存状态")
    save = page.get_by_role("button", name="保存版本", exact=True)
    export = page.get_by_role("button", name="导出成片", exact=True)
    undo = page.get_by_role("button", name="撤销一步", exact=True)
    first_protection = page.get_by_role("checkbox", name="保护首镜", exact=True)
    narration_protection = page.get_by_role("checkbox", name="保护旁白", exact=True)
    narration = page.get_by_role("slider", name="旁白起点", exact=True)
    clean = status.inner_text()
    first_protection.check()
    narration_protection.check()
    expect(export).to_be_enabled()

    expect(narration).to_have_attribute("aria-valuenow", "15")
    narration.press("ArrowRight")
    expect(narration).to_have_attribute("aria-valuenow", "16")
    expect(status).to_contain_text("旁白")
    expect(save).to_be_disabled()
    expect(export).to_be_disabled()
    undo.click()
    expect(narration).to_have_attribute("aria-valuenow", "15")
    expect(status).not_to_contain_text("旁白")
    expect(save).to_be_enabled()
    expect(export).to_be_enabled()

    shots = page.locator(".timeline .clip")
    page.locator(".insp-tabs").get_by_role("tab", name="镜头", exact=True).click()
    shots.first.click(position={"x": 10, "y": 10})
    in_point = page.get_by_role("spinbutton", name="入点", exact=True)
    out_point = page.get_by_role("spinbutton", name="出点", exact=True)
    first_start, first_end = in_point.input_value(), out_point.input_value()
    out_point.fill(f"{float(first_end) - 0.04:.2f}")
    out_point.blur()
    expect(out_point).not_to_have_value(first_end)
    expect(status).to_contain_text("首镜")
    expect(save).to_be_disabled()
    expect(export).to_be_disabled()
    undo.click()
    expect(out_point).to_have_value(first_end)
    expect(status).not_to_contain_text("首镜")
    expect(save).to_be_enabled()
    expect(export).to_be_enabled()

    # The fixture's crossfade overlaps both shots, so select the second shot directly.
    shots.nth(1).evaluate("shot => shot.click()")
    expect(shots.nth(1)).to_have_attribute("aria-current", "true")
    speed = page.get_by_role("combobox", name="速度", exact=True)
    speed.select_option("1/2")
    expect(first_protection).to_be_checked()
    expect(narration_protection).to_be_checked()
    expect(save).to_be_enabled()
    child, body = _save_version(page, save, status, clean)
    assert body["versionProtection"] == ["first", "voice"]
    base = _editor(page, body["parentJobId"], body["planId"])

    page.reload()
    expect(first_protection).to_be_checked()
    expect(narration_protection).to_be_checked()
    page.evaluate("sessionStorage.clear()")
    page.reload()
    expect(first_protection).to_be_checked()
    expect(narration_protection).to_be_checked()
    expect(shots).to_have_count(2)
    expect(shots.nth(1).locator(".clip-speed")).to_have_text("0.5×")
    expect(narration).to_have_attribute("aria-valuenow", "15")
    page.locator(".insp-tabs").get_by_role("tab", name="镜头", exact=True).click()
    shots.first.click(position={"x": 10, "y": 10})
    expect(in_point).to_have_value(first_start)
    expect(out_point).to_have_value(first_end)
    expect(speed).to_have_value("1/1")
    reopened = _editor(page, child, body["planId"])
    assert reopened["versionProtection"] == ["first", "voice"]
    assert reopened["narration"] == base["narration"]
    assert reopened["clips"][0] == base["clips"][0]
    _export(page, tmp_path, child)


def test_protection_only_saves_child_and_keeps_parent_protection(studio_audio):
    page = studio_audio
    status = page.get_by_role("status", name="版本保存状态")
    save = page.get_by_role("button", name="保存版本", exact=True)
    first = page.get_by_role("checkbox", name="保护首镜", exact=True)
    order = page.get_by_role("checkbox", name="保护镜头顺序", exact=True)
    clean = status.inner_text()

    order.check()
    first.check()
    expect(save).to_be_enabled()
    parent, parent_body = _save_version(page, save, status, clean)
    assert parent_body["versionProtection"] == ["first", "order"]
    plan = parent_body["planId"]
    parent_edit = _editor(page, parent, plan)
    base_edit = _editor(page, parent_body["parentJobId"], plan)
    assert parent_edit["versionProtection"] == ["first", "order"]
    assert parent_edit["clips"] == base_edit["clips"]

    expect(first).to_be_checked()
    expect(order).to_be_checked()
    first.uncheck()
    page.get_by_role("button", name="撤销修改", exact=True).click()
    expect(first).to_be_checked()
    expect(save).to_be_disabled()
    page.reload()
    expect(first).to_be_checked()
    first.uncheck()
    order.uncheck()
    expect(save).to_be_enabled()
    child, child_body = _save_version(page, save, status, clean)
    assert child != parent
    assert child_body["parentJobId"] == parent
    assert child_body["versionProtection"] == []
    child_edit = _editor(page, child, plan)
    assert child_edit["versionProtection"] == []
    assert child_edit["clips"] == parent_edit["clips"]
    assert _editor(page, parent, plan) == parent_edit

    page.evaluate("sessionStorage.clear()")
    with page.expect_response(f"**/api/creation/jobs/{child}/edit?*") as reopened:
        page.reload()
    assert reopened.value.ok, reopened.value.text()
    expect(first).not_to_be_checked()
    expect(order).not_to_be_checked()


def test_protected_order_survives_refresh_and_blocks_move(studio_audio):
    page = studio_audio
    page.keyboard.press("Control+k")
    command = page.get_by_label("命令输入", exact=True)
    command.fill("P055")
    command.press("Enter")
    expect(page.locator("#version-protection")).to_be_focused()
    order = page.get_by_role("checkbox", name="保护镜头顺序")
    order.check()
    page.reload()
    expect(order).to_be_checked()
    page.locator(".timeline .clip").first.click(position={"x": 10, "y": 10})
    page.get_by_role("button", name="后移", exact=True).click()
    expect(page.get_by_role("status", name="版本保存状态")).to_contain_text("顺序")
    expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_disabled()
    order.uncheck()
    expect(page.get_by_role("status", name="版本保存状态")).not_to_contain_text("顺序")


def test_saved_caption_and_layer_guard_reject_changes_and_undo(studio_audio):
    page = studio_audio
    select_shot(page).fill("开局先看左侧提示")
    layers = page.get_by_role("tab", name="叠加", exact=True)
    layers.click()
    page.get_by_label("叠加文字", exact=True).fill("左侧")
    page.get_by_role("button", name="添加文字", exact=True).click()
    expect(page.locator(".overlay-row")).to_have_count(1)
    save_captions(page)
    page.get_by_label("保护已有字幕设置", exact=True).check()
    page.get_by_label("保护叠加图层", exact=True).check()
    status = page.get_by_role("status", name="版本保存状态")
    undo = page.get_by_role("button", name="撤销一步", exact=True)
    layers.click()
    page.get_by_role("button", name="删除图层", exact=True).click()
    expect(status).to_contain_text("叠加图层")
    undo.click()
    expect(page.locator(".overlay-row")).to_have_count(1)
    page.locator(".insp-tabs").get_by_role("tab", name="镜头", exact=True).click()
    field = select_shot(page)
    field.fill("右侧")
    expect(status).to_contain_text("手写字幕")
    expect(page.get_by_role("button", name="导出成片", exact=True)).to_be_disabled()
    undo.click()
    expect(field).to_have_value("开局先看左侧提示")
    expect(page.get_by_role("button", name="导出成片", exact=True)).to_be_enabled()


def test_individual_shot_guard_blocks_speed_change_then_survives_undo_and_reload(studio_audio):
    page = studio_audio
    status = page.get_by_role("status", name="版本保存状态")
    save = page.get_by_role("button", name="保存版本", exact=True)
    export = page.get_by_role("button", name="导出成片", exact=True)
    clean = status.inner_text()
    guard = page.get_by_role("checkbox", name="保护第 2 镜", exact=True)
    scope = page.locator("#version-protection summary")
    scope.click()
    guard.check()
    parent, body = _save_version(page, save, status, clean)
    assert body["versionProtection"] == ["clip:" + body["clips"][1]["clipId"]]
    with page.expect_response(f"**/api/creation/jobs/{parent}/edit?*"):
        page.reload()
    scope.click()
    expect(guard).to_be_checked()
    second = page.locator(".timeline .clip").nth(1)
    second.evaluate("shot => shot.click()")
    expect(second).to_have_attribute("aria-current", "true")
    page.get_by_role("combobox", name="速度", exact=True).select_option("1/2")
    expect(status).to_contain_text("第 2 镜")
    expect(save).to_be_disabled()
    expect(export).to_be_disabled()
    page.get_by_role("button", name="撤销一步").click()
    expect(status).to_have_text(clean)
    expect(export).to_be_enabled()
    expect(guard).to_be_checked()
