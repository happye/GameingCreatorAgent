"""Real prepared media and FFmpeg, with a known-text OCR engine substitute."""

import asyncio
import hashlib
import json
import shutil
from dataclasses import replace
from fractions import Fraction
from uuid import uuid4

import pytest
from f_mixed_sources import FFMPEG, FFPROBE, http_json, run_ffmpeg
from test_inspection_http import workspace
from test_ocr_frames import line
from test_sqlite_store import CONFIG

from gamingcreator.application.media import SamplingParameters
from gamingcreator.application.ocr_frames import OcrBatch, OcrEngineIdentity
from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.ocr_frames import OcrReading
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

pw = pytest.importorskip("playwright.sync_api")
PROJECT = "artifacts/project"
pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
HUD = (
    "10001 11111 10001 11111 100    11111",
    "10001 10000 10001 10000 100    00001",
    "10001 10000 10001 10000 100    00010",
    "10001 11110 10001 11110 100    00100",
    "10001 10000 10001 10000 100    00100",
    "10001 10000 01010 10000 100    00100",
    "11111 11111 00100 11111 111    00100",
)


class FixtureOCR:
    calls = 0

    def identity(self):
        return OcrEngineIdentity("fixture-screen-text", "fixture")

    async def recognize(self, images, _languages, _context):
        self.calls += 1
        assert len(images) >= 2 and images[1].read_bytes().startswith(b"\xff\xd8")
        return OcrBatch(
            ("en-US",), (OcrReading(1, "en-US", 160, 90, (line("LEVEL 7"),)),), frozenset()
        )


async def prepared_source(root, source, run):
    project = root / PROJECT
    bundle = await FfmpegMediaProcessor(root).preprocess(
        source,
        project / "runs" / run / "media",
        SamplingParameters(interval_seconds=Fraction(1, 2), max_width=160, max_frames=6),
        CancellationContext("prepare-hud", 45),
    )
    config = replace(
        CONFIG,
        analysis=replace(
            CONFIG.analysis, schema_version=2, price_version="fixture", sampling_interval_ms=500
        ),
    )
    store = await SqliteTimelineStore.open(project)
    try:
        await store.create_run(run, bundle.asset, config)
        await store.begin_stage(run, "media", bundle.asset.sha256)
        await store.persist_media_bundle(run, bundle)
        await store.finish_media_preparation(run)
    finally:
        await store.close()
    return bundle


def synthetic_hud(root):
    tools = root / ".tools/ffmpeg/bin"
    tools.mkdir(parents=True)
    for executable in (FFMPEG, FFPROBE):
        if not executable.is_file():
            pytest.skip("本机未准备项目内的 FFmpeg 和 FFprobe")
        try:
            (tools / executable.name).hardlink_to(executable)
        except OSError:
            shutil.copy2(executable, tools / executable.name)
    ppm = root / "HUD.ppm"
    pixels = bytearray(b"\x19\x17\x31" * 160 * 90)
    for row, mask in enumerate(HUD):
        for column, bit in enumerate(mask):
            if bit != "1":
                continue
            for y in range(8 + row * 3, 11 + row * 3):
                start = (y * 160 + 10 + 3 * column) * 3
                pixels[start : start + 9] = b"\xff" * 9
    ppm.write_bytes(b"P6\n160 90\n255\n" + pixels)
    footage = root / "footage"
    footage.mkdir()
    source = footage / "hud.mp4"
    run_ffmpeg(
        [
            "-loop",
            "1",
            "-i",
            str(ppm),
            "-t",
            "3",
            "-r",
            "30",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(source),
        ]
    )
    run = uuid4().hex
    return run, asyncio.run(prepared_source(root, source, run))


def pass_prepared_scan(page, base, run, engine):
    toggle = page.get_by_role("button", name="画面文字", exact=True)
    scan = page.get_by_role("button", name="识别画面文字", exact=True)
    panel = page.get_by_role("region", name="画面文字", exact=True)
    path = "**/api/frame-text?*"
    page.goto(base + "/studio")
    pw.expect(page.get_by_label("预览窗")).to_have_attribute(
        "data-source-clock", "ready", timeout=20000
    )
    pw.expect(scan).to_have_count(0)
    assert engine.calls == 0

    def wrong_scope(route):
        result = route.fetch()
        body = result.json()
        assert result.ok and body["runId"] == run and body["available"] is False
        route.fulfill(response=result, json={**body, "sourceSha256": "f" * 64})

    page.route(path, wrong_scope)
    toggle.click()
    pw.expect(panel.get_by_role("status")).to_contain_text("报告与当前原片不一致")
    pw.expect(scan).to_have_count(0)
    page.unroute(path, wrong_scope)
    retry = panel.get_by_role("button", name="重新核对画面取帧")
    retry.click()
    pw.expect(scan).to_be_enabled()
    assert engine.calls == 0

    def stale_proof(route):
        body = {**route.request.post_data_json, "mediaProof": "0" * 64}
        route.continue_(post_data=json.dumps(body))

    page.route("**/api/ocr-frames", stale_proof)
    with page.expect_response("**/api/ocr-frames") as attempted:
        scan.click()
    assert attempted.value.status == 400 and engine.calls == 0
    pw.expect(scan).to_have_count(0)
    page.unroute("**/api/ocr-frames", stale_proof)
    retry.click()
    panel.get_by_label("识别密度").select_option("full")
    with page.expect_response("**/api/ocr-frames") as completed:
        scan.click()
    result = completed.value.json()
    assert completed.value.ok and engine.calls == 1, result
    assert result["contentVerified"] and result["paidRequests"] == 0
    assert result["preparedMediaSha256"] == completed.value.request.post_data_json["mediaProof"]
    search = panel.get_by_label("搜索画面文字")
    search.fill("LEVEL 7")
    match = panel.locator("[data-frame-text-time-us]")
    pw.expect(match).to_have_attribute("data-frame-text-time-us", "500000")
    match.click()
    page.wait_for_function(
        "Math.abs(document.querySelector('.viewer video').currentTime - .5) < .1"
    )
    page.reload()
    toggle.click()
    pw.expect(search).to_be_visible()
    assert engine.calls == 1


def test_prepared_hud_opens_verified_local_ocr_without_starting_analysis(tmp_path, monkeypatch):
    run, bundle = synthetic_hud(tmp_path)
    engine = FixtureOCR()
    monkeypatch.setattr("gamingcreator.ui.server.WindowsOcrEngine", lambda _: engine)
    database = tmp_path / PROJECT / "timeline.sqlite3"
    before = hashlib.sha256(database.read_bytes()).hexdigest()
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        writes = []
        page.on(
            "request",
            lambda request: writes.append(request.url) if request.method == "POST" else None,
        )
        try:
            pass_prepared_scan(page, base, run, engine)
            response = http_json(base, f"/api/runs?project={PROJECT}")["runs"][0]
            assert response["preparedPreview"] is True and response["completedEligible"] is False
            assert response["searchEligible"] is False
            image = bundle.images[0].path
            image.write_bytes(image.read_bytes() + b"changed")
            page.reload()
            page.get_by_role("button", name="画面文字", exact=True).click()
            pw.expect(page.locator("[data-frame-text-status]")).to_have_attribute(
                "data-frame-text-status", "error"
            )
            pw.expect(page.get_by_role("button", name="识别画面文字", exact=True)).to_have_count(0)
            assert engine.calls == 1
            assert len(writes) == 2 and all(url == base + "/api/ocr-frames" for url in writes)
        finally:
            browser.close()
    assert hashlib.sha256(database.read_bytes()).hexdigest() == before
