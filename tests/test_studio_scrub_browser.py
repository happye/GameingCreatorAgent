"""The plan preview slider and timeline ruler seek on the same output clock."""

import pytest
from test_creation_jobs import service  # noqa: F401
from test_narration_jobs import engine  # noqa: F401
from test_studio_audio_graph_browser import studio_audio  # noqa: F401

expect = pytest.importorskip("playwright.sync_api").expect
pytestmark = pytest.mark.browser


def test_preview_and_ruler_drag_share_output_playhead(studio_audio):  # noqa: F811
    page = studio_audio
    progress = page.get_by_role("slider", name="方案预览进度")
    expect(progress).to_be_enabled()
    max_frame = int(progress.get_attribute("max"))
    box = progress.bounding_box()
    assert box is not None
    x, y = box["x"], box["y"] + box["height"] / 2
    page.mouse.move(x + box["width"] * 0.12, y)
    page.mouse.down()
    page.mouse.move(x + box["width"] * 0.35, y, steps=8)
    page.mouse.up()
    page.wait_for_function(
        "([slider, max]) => Number(slider.value) > max * 0.25",
        arg=[progress.element_handle(), max_frame],
    )
    head = page.locator("[data-track='picture'] .playhead")
    left_before = head.evaluate("head => parseFloat(head.style.left)")
    assert left_before > 0

    ruler = page.get_by_label("输出时间刻度")
    box = ruler.bounding_box()
    assert box is not None
    x, y = box["x"], box["y"] + box["height"] / 2
    page.mouse.move(x + box["width"] * 0.25, y)
    page.mouse.down()
    page.mouse.move(x + box["width"] * 0.75, y, steps=8)
    # Pointer movement seeks while still held, before any release/click.
    page.wait_for_function(
        "([slider, max]) => Number(slider.value) > max * 0.65",
        arg=[progress.element_handle(), max_frame],
    )
    page.mouse.up()
    assert head.evaluate("head => parseFloat(head.style.left)") > left_before
