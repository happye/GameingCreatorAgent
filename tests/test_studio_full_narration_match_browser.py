"""Preserve all measured speech, not just an introduction before the first swap."""

import asyncio
import json
from fractions import Fraction
from functools import partial
from urllib.parse import parse_qs, urlsplit

import pytest
from f_mixed_sources import wait_job
from test_creation_audio_render import amplitude, pcm
from test_inspection_http import workspace
from test_narration_jobs import engine as engine
from test_studio_caption_editor_browser import save_captions
from test_studio_long_pair_match_browser import (
    CAPTION,
    COMMAND,
    RUN_B,
    open_nine,
    pending_record,
    preview,
    saved_nine,
    seed_long,
)
from test_studio_music_sketches_browser import timed_tone
from test_studio_pair_match_browser import PREVIEW, editor, pending, pw

from gamingcreator.domain.creation_subtitles import parse_srt

pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
TEXT = "沿着石板路去北门看看" * 7 + "。" + "然后从门前出发过桥到达对岸" * 6 + "。"
ONE = "保留整段旁白，第3镜换成采集（等长）"
TWO = COMMAND.replace("开头", "整段")


def refuse_unconfirmed(page, posts):
    msg = page.locator(".dock.assistant .dock-msg")
    preview(page, COMMAND)
    pw.expect(msg).to_contain_text("延伸至中镜")
    for invalid in (
        ONE.replace("（等长）", "并缩短1秒"),
        "保留整段旁白，把地图画面换成采集（等长）",
    ):
        preview(page, invalid)
        pw.expect(msg).to_contain_text("仅限按镜号等长替换")
    path = "**/api/inspect?*"

    attempted = []

    def add_transcript(at, route):
        if parse_qs(urlsplit(route.request.url).query)["run"] != [RUN_B]:
            route.continue_()
            return
        attempted.append(at)
        response = route.fetch()
        data = response.json()
        data["transcripts"] = [{"startUs": at, "endUs": at + 100_000, "text": "对白"}]
        route.fulfill(response=response, json=data)

    for at in (2_000_000, 10_000_000):
        handler = partial(add_transcript, at)
        page.route(path, handler)
        preview(page, ONE)
        pw.expect(msg).to_contain_text("原片对白")
        pw.expect(page.get_by_role("button", name="预览改动")).to_be_enabled()
        page.unroute(path, handler)
    assert attempted == [2_000_000, 10_000_000]
    assert not posts and not pending(page)


def check_drift(page, base, parent):
    dock = page.locator(".dock.assistant")
    consent = dock.get_by_role("checkbox")
    apply = dock.get_by_role("button", name="应用", exact=True)
    msg = dock.locator(".dock-msg")
    preview(page, ONE)
    pw.expect(msg).to_contain_text("保留整段旁白（2 句）")
    assert pending_record(page)["wholeVoice"] is True
    assert TEXT[:10] not in json.dumps(pending_record(page), ensure_ascii=False)
    consent.check()

    def shift(route):
        response = route.fetch()
        data = response.json()
        first, second = data["spans"]
        first["endSample"] += 1
        second["startSample"] += 1
        route.fulfill(response=response, json=data)

    path = "**/narration-timing?*"
    page.route(path, shift)
    apply.click()
    pw.expect(msg).to_contain_text("已变化")
    page.unroute(path, shift)
    pw.expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_disabled()
    dock.get_by_role("button", name="放弃换镜记录").click()
    pw.expect(dock.get_by_role("button", name="放弃换镜记录")).to_have_count(0)
    assert not pending(page)
    open_nine(page, base, parent)


def test_keep_spanning_narration(tmp_path, monkeypatch, engine):
    timed_tone(engine, monkeypatch)
    _, overlays = asyncio.run(seed_long(tmp_path))
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        parent = saved_nine(base, overlays, voice_text=TEXT)
        old = editor(base, parent)
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(10000)
            posts = []
            page.on(
                "request",
                lambda r: posts.append(urlsplit(r.url).path) if r.method == "POST" else None,
            )
            open_nine(page, base, parent)
            refuse_unconfirmed(page, posts)
            check_drift(page, base, parent)
            assert posts == [PREVIEW]
            dock = page.locator(".dock.assistant")
            preview(page, TWO)
            pw.expect(dock.locator(".dock-msg")).to_contain_text("保留整段旁白（2 句）")
            consent = dock.get_by_role("checkbox")
            consent.check()
            open_nine(page, base, parent)
            dock.get_by_role("button", name="重新核对换镜预览").click()
            pw.expect(consent).not_to_be_checked()
            consent.check()
            dock.get_by_role("button", name="应用", exact=True).click()
            pw.expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_enabled()
            revised_id = save_captions(page)
            revised = editor(base, revised_id)
            assert editor(base, parent) == old
            assert engine.synthesized == 1
            for key in (
                "narration",
                "narrationAsset",
                "overlays",
                "audioMix",
                "subtitleOverrides",
                "versionProtection",
            ):
                assert revised.get(key) == old.get(key)
            assert [i for i, clip in enumerate(revised["clips"]) if clip != old["clips"][i]] == [
                2,
                4,
            ]
            assert [(r["outputStartFrame"], r["outputFrames"]) for r in revised["clips"]] == [
                (90 * i, 90) for i in range(9)
            ]
            page.get_by_role("tab", name="导出", exact=True).click()
            page.locator(".subtitle-choice").select_option("sidecar")
            with page.expect_response("**/api/creation/renders") as result:
                page.locator(".export-movie").click()
            job = result.value.json()["jobId"]
            state = wait_job(base, job, 120)
            assert state["status"] == "completed", state.get("error")
            files = tmp_path / ".cache/workspace/creations/jobs" / job / "result"
            receipt = json.loads((files / "receipt.json").read_bytes())
            assert receipt["frames"] == 810
            assert receipt["narration"]["selection"] == old["narration"]
            assert (files / "narration.txt").read_text(encoding="utf-8") == TEXT
            srt = (files / "subtitles.srt").read_text(encoding="utf-8")
            assert [(cue.start, cue.end, cue.text) for cue in parse_srt(srt)] == [
                (Fraction(3, 10), Fraction(74, 10), TEXT[:71]),
                (Fraction(74, 10), Fraction(153, 10), TEXT[71:]),
                (Fraction(9), Fraction(12), CAPTION),
            ]
            samples = pcm(files / "video.mp4")
            for start in (0.4, 6, 7.1, 9, 12, 14.1):
                assert amplitude(samples, 660, start, start + 0.6) > 0.1
            assert amplitude(samples, 660, 16, 17) < 0.005
        finally:
            browser.close()
