"""Studio compares existing action evidence on the validated source clock."""

from urllib.parse import urlencode

import pytest
from shot_hard_case_fixtures import FFMPEG
from test_benchmark_source_clock_browser import synthesize
from test_inspection_http import workspace
from test_preview_clock_align_browser import _seed_from_file

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.browser, pytest.mark.skipif(not FFMPEG.is_file(), reason="local FFmpeg")]


def _frame_text(project, run, asset):
    return {
        "schemaVersion": "frame-text-v1",
        "ocrSchemaVersion": "ocr-frames-v1",
        "available": True,
        "project": project,
        "runId": run,
        "sourceSha256": asset.sha256,
        "durationUs": asset.duration_us,
        "density": "full",
        "every": 1,
        "framesDigest": "a" * 64,
        "engine": {
            "name": "fixture",
            "platform": "Windows",
            "usedLanguages": [],
            "unavailableLanguages": [],
        },
        "summary": {"frames": 2, "framesWithText": 2, "failedFrames": 0},
        "frames": [
            {"timeUs": time, "lines": [{"text": text, "likelyText": True}]}
            for time, text in [(850_000, "任务完成"), (1_500_000, "另一窗口文字")]
        ],
        "contentVerified": True,
        "readOnly": True,
        "paidRequests": 0,
        "humanReviewed": False,
    }


def _inspect(route, project, run, inspected):
    response = route.fetch()
    payload = response.json()
    inspected.update(payload["media"]["sourceClock"])
    original = payload["timeline"][0]
    payload.update(
        timeline=[
            {**original, "startUs": 500_000, "endUs": 1_000_000, "evidenceIds": ["center"]},
            {
                **original,
                "eventId": "sparse",
                "startUs": 1_700_000,
                "endUs": 1_900_000,
                "evidenceIds": [],
            },
        ],
        evidence=[
            {
                "id": name,
                "kind": "image",
                "startUs": time,
                "url": "/api/evidence?" + urlencode({"project": project, "run": run, "id": name}),
            }
            for name, time in [
                ("later", 1_650_000),
                ("after", 1_100_000),
                ("center", 850_000),
                ("older", 180_000),
                ("before", 350_000),
                ("first", 500_000),
                ("same-time", 850_000),
            ]
        ],
        transcripts=[
            {"startUs": 100_000, "endUs": 200_000, "text": "窗口外的语音"},
            {"startUs": 300_000, "endUs": 550_000, "text": "没有成功", "uncertainty": "可能听错"},
        ],
    )
    route.fulfill(response=response, json=payload)


def _wait_for_paused_source(page, clock, time):
    player_time = (clock["originUs"] + time) / 1_000_000
    page.wait_for_function(
        """target => {
            const video = document.querySelector('.viewer video');
            return video.paused && !video.seeking && Math.abs(video.currentTime - target) < .045;
        }""",
        arg=player_time,
    )


def test_studio_reviews_adjacent_action_frames_and_compares_voice_with_hud(tmp_path):
    source = tmp_path / "source.mp4"
    synthesize(source, "nonzero")
    run = "a" * 32
    project, bundle, _timeline = _seed_from_file(tmp_path, source, run_id=run)
    reference = project.relative_to(tmp_path).as_posix()
    reads, writes, clock = [], [], {}

    def load_text(route):
        reads.append(route.request.url)
        route.fulfill(json=_frame_text(reference, run, bundle.asset))

    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.route("**/api/inspect?*", lambda route: _inspect(route, reference, run, clock))
            page.route("**/api/frame-text?*", load_text)
            page.route("**/api/evidence?*", lambda route: route.fulfill(status=204))
            page.on(
                "request",
                lambda request: writes.append(request.url) if request.method == "POST" else None,
            )
            page.goto(f"{base}/studio")
            expect = playwright.expect
            viewer = page.get_by_label("预览窗")
            expect(viewer).to_have_attribute("data-source-clock", "ready", timeout=20000)
            assert clock["originUs"] > 0
            clips = page.locator(".analysis-interval")
            clips.first.click()
            assert reads == []
            panel = page.locator(".action-review")
            panel.locator("summary").press("Space")
            frames = panel.locator("[data-action-frame-us]")
            expect(frames).to_have_count(4)
            assert frames.evaluate_all("buttons => buttons.map(b => +b.dataset.actionFrameUs)") == [
                350_000,
                500_000,
                850_000,
                1_100_000,
            ]
            for frame, time in zip(
                frames.all(), [350_000, 500_000, 850_000, 1_100_000], strict=True
            ):
                frame.press("Space")
                _wait_for_paused_source(page, clock, time)
            expect(panel).to_contain_text("没有成功")
            expect(panel).to_contain_text("任务完成")
            expect(panel).not_to_contain_text("窗口外的语音")
            expect(panel).not_to_contain_text("另一窗口文字")
            panel.get_by_role("button", name="回放核对窗口").click()
            expect(viewer).to_contain_text("仅播放动作核对片段")
            _wait_for_paused_source(page, clock, 1_100_000)
            panel.get_by_role("button", name="回放语音", exact=False).click()
            expect(viewer).to_contain_text("仅播放语音对照片段")
            expect(viewer.get_by_label("预览进度")).to_have_attribute("min", "350000")
            _wait_for_paused_source(page, clock, 550_000)
            panel.get_by_role("button", name="定位画面文字", exact=False).click()
            _wait_for_paused_source(page, clock, 850_000)
            choice = panel.get_by_label("本页观察（临时）")
            expect(choice).to_have_value("pending")
            choice.select_option("conflict")
            page.get_by_role("button", name="画面文字", exact=True).click()
            expect(page.get_by_label("搜索画面文字")).to_be_visible()
            assert len(reads) == 1
            clips.last.click()
            panel.locator("summary").click()
            expect(choice).to_have_value("pending")
            expect(panel.locator("[data-action-frame-us]")).to_have_count(1)
            expect(panel).to_contain_text("缺少分析区间内、后的采样帧")
            expect(panel).to_contain_text("无法据此判断“最后一次”")
            assert writes == []
        finally:
            browser.close()
