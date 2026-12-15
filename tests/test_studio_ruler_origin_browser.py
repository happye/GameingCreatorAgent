"""The ruler's painted width and pointer origin must follow the same clock."""

import pytest
from f_mixed_sources import run_ffmpeg
from test_inspection_http import workspace
from test_preview_clock_align_browser import _seed_from_file
from test_studio_render_progress_browser import PROJECT, done

pw = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]


def _measure(page, ruler, fraction):
    x, y = ruler.evaluate(
        """(ruler, fraction) => {
        const area = ruler.closest('.track-area');
        const box = area.getBoundingClientRect();
        const before = ruler.getBoundingClientRect();
        area.scrollLeft += before.x + before.width*fraction - box.x - box.width/2;
        const rect = ruler.getBoundingClientRect();
        // Use the actual event coordinate, not a guessed integral mouse position.
        ruler.addEventListener('pointerdown', e => {
            ruler.dataset.expected = String(Math.round((e.clientX - rect.left) * 2700 / rect.width));
        }, {once:true});
        return [rect.x + rect.width*fraction, rect.y + rect.height/2];
    }""",
        fraction,
    )
    page.mouse.click(x, y)
    frame = int(page.get_by_label("方案预览进度", exact=True).input_value())
    return frame - int(ruler.get_attribute("data-expected"))


def test_ninety_seconds_seek_uses_painted_ruler_width(tmp_path):
    source = tmp_path / "ninety.mp4"
    run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=160x90:r=30:d=90",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(source),
        ]
    )
    _, bundle, _ = _seed_from_file(tmp_path, source, run_id="a" * 32)
    clip = dict(runId="a" * 32, sourceSha256=bundle.asset.sha256, startUs=0, endUs=90_000_000)
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        plan = done(base, "manual-plans", projectId=PROJECT, clips=[clip], game="project")["jobId"]
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1360, "height": 925})
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={plan}")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            ruler = page.get_by_label("输出时间刻度", exact=True)
            pw.expect(ruler).to_be_visible()
            offsets = {}
            for zoom in ("适应窗口", "2倍", "4倍", "8倍"):
                control = page.get_by_role("button", name=zoom, exact=True)
                control.click()
                pw.expect(control).to_have_attribute("aria-pressed", "true")
                offsets[zoom] = [_measure(page, ruler, fraction) for fraction in (0.2, 0.5, 0.8)]
            assert offsets == dict.fromkeys(offsets, [0, 0, 0])
        finally:
            browser.close()
