"""Time requests keep original microseconds and never change the ranked search."""

# ruff: noqa: F811

import pytest
from test_studio_crosscut_browser import (  # noqa: F401
    PROJECT,
    RUN_A,
    RUN_B,
    crosscut,
    crosscut_media,
)

expect = pytest.importorskip("playwright.sync_api").expect
pytestmark = pytest.mark.browser


def _search(page):
    page.reload()
    panel = page.locator(".clip-search")
    panel.get_by_label("搜索方式").select_option("time")
    panel.get_by_label("搜索范围").select_option("all")
    return panel


def _find(panel, query):
    panel.get_by_label("搜索片段", exact=True).fill(query)
    panel.get_by_role("button", name="按时间定位", exact=True).click()


def test_exact_head_tail_unmatched_and_persisted_time_range(crosscut):
    page, _, state = crosscut
    panel = _search(page)
    _find(panel, "00:02.125–00:03.750")
    expect(panel.locator(".hit")).to_have_count(2)
    item = panel.locator(f'[data-time-run="{RUN_B}"]')
    item.get_by_role("button", name="加入片段篮").click()
    item.locator(".hit-main").click()
    page.wait_for_function(
        """() => [...document.querySelectorAll('video')].some(v =>
        v.currentSrc.includes('run=' + 'b'.repeat(32)) && v.currentTime >= 2.12)"""
    )
    _find(panel, "片尾2秒")
    expect(item).to_contain_text("11.000–13.000")
    _find(panel, "开头1.75秒")
    expect(item).to_contain_text("0.000–1.750")
    _find(panel, "第15秒")
    expect(panel).to_contain_text("超出可播放画面")
    expect(panel.locator(".hit")).to_have_count(0)
    _find(panel, "00:65")
    expect(panel.get_by_role("alert")).to_contain_text("时间格式")
    _find(panel, "5秒到2秒")
    expect(panel.get_by_role("alert")).to_contain_text("结束时间")
    page.reload()
    expect(page.get_by_role("button", name="用片段篮直接剪辑")).to_be_enabled()
    saved = page.evaluate("() => JSON.parse(localStorage.getItem('studio-basket-v1'))")
    assert [(r["runId"], r["startUs"], r["endUs"]) for r in saved[PROJECT]] == [
        (RUN_B, 2_125_000, 3_750_000)
    ]
    assert not state["posts"]


@pytest.mark.parametrize("crosscut", ["partial"], indirect=True)
def test_relative_time_orders_each_source_and_discloses_missing_windows(crosscut):
    page, _, state = crosscut
    panel = _search(page)
    first = panel.locator(f'[data-time-run="{RUN_A}"]')
    second = panel.locator(f'[data-time-run="{RUN_B}"]')
    _find(panel, "第一次采集前2秒")
    expect(first).to_contain_text("没有匹配")
    expect(second).to_contain_text("0.000–1.000")
    expect(second).to_contain_text("已截到画面边界")
    expect(second).to_contain_text("已核验 2 / 3")
    _find(panel, "最后一次采集后2秒")
    expect(second).to_contain_text("10.500–12.500")
    expect(second).to_contain_text("含未核验窗口")
    expect(panel).to_contain_text("不能证明全片首次或最后一次")
    second.locator("summary").click()
    expect(second).to_contain_text("回看缺口 11.000–12.000")
    _find(panel, "攻击前后1秒")
    expect(first.locator(".hit")).to_have_count(2)
    expect(first).to_contain_text("1.000–3.500")
    first.get_by_role("button", name="核对动作").first.click()
    expect(page.locator(".action-review")).to_be_visible()
    expect(page.locator(".action-review").locator("summary")).to_have_text("多帧动作核对")
    _find(panel, "最后一次不存在的画面")
    expect(panel).to_contain_text("找到 0 段")
    assert not state["posts"]
