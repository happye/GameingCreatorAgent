"""An optional final shot extends picture, never the measured narration or captions."""

import pytest
from test_studio_script_first_browser import (
    MANUAL_PLAN,
    NARRATIONS,
    TIMING_PATH,
    _fill_box,
    _lock_script,
    _reopen_script,
    playwright,
)
from test_studio_script_first_browser import crosscut_media as crosscut_media
from test_studio_script_first_browser import script_first as script_first

pytestmark = pytest.mark.browser
expect = playwright.expect
DRAFT = """() => {
    const k = Object.keys(localStorage).find(k=>k.startsWith("studio-script-first-v1:"));
    return JSON.parse(localStorage[k]).locked;
}"""


def _fill_first(dialog):
    box = _fill_box(dialog)
    box.get_by_role("checkbox").first.check()
    box.get_by_role("button", name="预览顺序填空").click()
    box.get_by_role("button", name="采用顺序填空").click()
    expect(dialog.get_by_role("button", name="生成带旁白首版")).to_be_enabled()


def _append(dialog):
    box = dialog.locator(".script-tail")
    if box.get_attribute("open") is None:
        box.locator("summary").click()
    seconds = box.get_by_label("目标总秒数")
    seconds.fill("10")
    expect(box).to_contain_text("原分镜 75 帧，待补 225 帧，合计 300 帧")
    box.get_by_role("button", name="添加无旁白收尾").click()
    expect(dialog.locator("[data-script-shot]")).to_have_count(3)
    expect(dialog.get_by_role("button", name="生成带旁白首版")).to_be_disabled()
    return box


@pytest.mark.parametrize("script_first", ["prepared"], indirect=True)
def test_ending_added_to_recovered_script_can_be_removed_and_refilled_without_touching_voice(
    script_first,
):
    page, runs, posts, reads = script_first
    dialog = _lock_script(page)
    _fill_first(dialog)
    original = page.evaluate(DRAFT)
    assert "tailSeconds" not in original
    dialog = _reopen_script(page)
    dialog.get_by_role("button", name="恢复并核对已选画面").click()
    panel = dialog.locator(".script-tail")
    panel.locator("summary").click()
    expect(panel.get_by_label("目标总秒数")).to_have_value("90")
    expect(panel).to_contain_text("待补 2625 帧")
    panel.get_by_label("目标总秒数").fill("2")
    expect(panel).to_contain_text("目标短于原旁白")
    expect(panel.get_by_role("button", name="添加无旁白收尾")).to_be_disabled()
    assert page.evaluate(DRAFT) == original
    _append(dialog)
    _fill_first(dialog)
    expect(dialog.locator("[data-script-shot]").last).to_contain_text("2.500–10.000 秒")
    assert page.evaluate(DRAFT)["rows"][:-1] == original["rows"]
    panel.get_by_role("button", name="移除无旁白收尾").click()
    expect(dialog.locator("[data-script-shot]")).to_have_count(2)
    assert page.evaluate(DRAFT) == original
    _append(dialog)
    _fill_first(dialog)
    dialog = _reopen_script(page)
    dialog.get_by_role("button", name="恢复并核对已选画面").click()
    expect(dialog.locator("[data-script-shot]")).to_have_count(3)
    expect(panel).to_contain_text("总长 10 秒（300 帧）")
    assert page.evaluate(DRAFT)["rows"][:-1] == original["rows"]
    assert "/api/inspect" not in reads
    assert [p for p, _ in posts] == [NARRATIONS]
    with page.expect_response(f"**{MANUAL_PLAN}") as saved:
        dialog.get_by_role("button", name="生成带旁白首版").click()
    clips = saved.value.request.post_data_json["clips"]
    assert [(c["runId"], c["startUs"], c["endUs"]) for c in clips] == [
        (runs[0]["id"], 0, 1_000_000),
        (runs[0]["id"], 1_000_000, 2_500_000),
        (runs[0]["id"], 2_500_000, 10_000_000),
    ]
    assert [p for p, _ in posts] == [NARRATIONS, MANUAL_PLAN]


def test_ending_is_not_a_search_term_and_needs_one_continuous_original_range(script_first):
    page, _, posts, _ = script_first
    dialog = _lock_script(page)
    dialog.get_by_label("第 2 段画面关键词").fill("采集")
    dialog.get_by_role("button", name="重找第 2 段").click()
    expect(dialog.get_by_role("button", name="生成带旁白首版")).to_be_enabled()
    original = page.evaluate(DRAFT)
    box = _append(dialog)
    last = dialog.locator("[data-script-shot]").last
    expect(last.get_by_role("button", name="重找第 3 段")).to_have_count(0)
    last.get_by_role("button", name="手动选画面").click()
    last.get_by_label("第 3 段入点秒").fill("5.500001")
    expect(last).to_contain_text("原片范围不足")
    expect(last.get_by_role("button", name="采用这段原片")).to_be_disabled()
    expect(box.get_by_role("button", name="移除无旁白收尾")).to_be_disabled()
    last.get_by_role("button", name="取消手动选画面").click()
    box.get_by_role("button", name="移除无旁白收尾").click()
    expect(dialog.locator("[data-script-shot]")).to_have_count(2)
    assert page.evaluate(DRAFT) == original
    assert [p for p, _ in posts] == [NARRATIONS]


@pytest.mark.parametrize("script_first", ["prepared"], indirect=True)
@pytest.mark.parametrize(
    "change", ["stale", "timing", "draft_seconds", "draft_frames", "draft_semantic"]
)
def test_ending_refuses_stale_audio_other_tab_and_invalid_draft(script_first, change):
    page, _, posts, _ = script_first
    dialog = _lock_script(page)
    if change.startswith("draft"):
        _append(dialog)
    if change == "timing":
        page.route(
            f"**{TIMING_PATH}?*",
            lambda route: route.fulfill(status=409, json={"error": {"message": "录音变化"}}),
        )
    else:
        page.evaluate(
            """kind => {
            const k = Object.keys(localStorage).find(k=>k.startsWith("studio-script-first-v1:"));
            const d = JSON.parse(localStorage[k]);
            if (kind === 'draft_seconds') d.locked.tailSeconds="10";
            if (kind === 'draft_frames') d.locked.rows.at(-1).frames++;
            if (kind === 'draft_semantic') d.locked.rows.at(-1).keyword="伪观察";
            if (kind === 'stale') d.locked.rows[0].keyword="另一页";
            localStorage[k]=JSON.stringify(d);
        }""",
            change,
        )
    before = page.evaluate(DRAFT)
    if change.startswith("draft"):
        dialog = _reopen_script(page)
        dialog.get_by_role("button", name="恢复并核对已选画面").click()
        expect(dialog.locator("[data-script-shot]")).to_have_count(0)
    else:
        panel = dialog.locator(".script-tail")
        panel.locator("summary").click()
        panel.get_by_role("button", name="添加无旁白收尾").click()
        expect(dialog.locator("[data-script-shot]")).to_have_count(2)
    expect(dialog.locator(".script-status")).not_to_be_empty()
    expect(dialog.get_by_role("button", name="停止等待")).to_have_count(0)
    assert page.evaluate(DRAFT) == before
    assert [p for p, _ in posts] == [NARRATIONS]


def test_ending_exact_one_frame_and_full_slot_limits(script_first):
    page, _, posts, _ = script_first
    result = page.evaluate("""async () => {
        const {endingRow} = await import('/assets/studio/script_fill.js');
        const attempt = (frames,time,count=1)=>{
            const rows=Array.from({length:count},(_,i)=>({frames,startFrame:i*frames}));
            try {return endingRow(rows,time,30)?.frames ?? null;} catch (e) {return e.message;}
        };
        return [attempt(2373,90),attempt(2700,90),attempt(2699,90),attempt(2701,90),
            attempt(30,100,100),attempt(30,101,100),attempt(29,86400),
            attempt(29,1.5),attempt(29,0),attempt(29,86401)];
    }""")
    assert result[:3] == [327, None, 1]
    assert "目标短于" in result[3]
    assert result[4] is None
    assert "100 镜" in result[5]
    assert "24 小时" in result[6]
    assert all("整数秒" in item for item in result[7:])
    assert not posts
