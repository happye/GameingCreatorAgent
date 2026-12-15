"""Studio SRT always follows segments; verified words are a burn-only option."""

import asyncio

import pytest
from f_mixed_sources import wait_job
from test_asr_models import MODEL, _write_catalog
from test_asr_words_cli import FakeWords
from test_creation_render import run_tool
from test_inspection_http import workspace
from test_sqlite_store import HASH
from test_studio_caption_preview import _assert_ass_preview
from test_studio_fcpxml_silent_browser import PROJECT, seed
from test_studio_render_progress_browser import done

from gamingcreator.application.asr_word_timing import AsrWord
from gamingcreator.domain.creation_subtitles import parse_srt
from gamingcreator.domain.models import TranscriptSegment
from gamingcreator.domain.time import SourceRange
from gamingcreator.infrastructure.asr_words import transcribe_project_words
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

pw = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
SEGMENT = "original segment"
WORDS = ["first", "second"]


async def add_speech(root, run, *, start=123_000):
    project = root / PROJECT
    store = await SqliteTimelineStore.open(project)
    try:
        bundle = await store.load_media_bundle(run)
        asset = bundle.asset
        speech = TranscriptSegment(
            asset.media_id, SourceRange(start, 1_876_000, asset.duration_us), SEGMENT
        )
        await store.begin_stage(run, "asr", HASH)
        await store.persist_timeline(run, "asr", (), (speech,), HASH)
    finally:
        await store.close()
    _write_catalog(root)
    provider = FakeWords(
        tuple(
            AsrWord(asset.media_id, SourceRange(a, b, asset.duration_us), text)
            for (a, b), text in zip(
                ((200_000, 700_000), (1_100_000, 1_700_000)), WORDS, strict=True
            )
        )
    )
    result = await transcribe_project_words(project, run, MODEL, root, provider=provider)
    assert result.word_count == 2 and provider.calls == 1
    return result.result_hash


def projection(page, action, mode):
    with page.expect_response(
        lambda r: (
            r.url.endswith("/api/creation/subtitle-preview")
            and r.request.post_data_json["subtitleMode"] == mode
            and (mode != "burn" or "asrWords" in r.request.post_data_json)
        )
    ) as response:
        action()
    assert response.value.ok, response.value.text()
    body = response.value.json()
    assert body["mode"] == mode and body["wordHighlights"] is (mode == "burn")
    pw.expect(page.get_by_label("字幕预览", exact=True)).to_have_attribute(
        "data-subtitle-source", "words" if mode == "burn" else "segment"
    )
    return response.value.request.post_data_json, body["cues"]


def render(page, base, root, mode):
    with page.expect_response("**/api/creation/renders") as sent:
        page.locator(".export-movie").click()
    body = sent.value.request.post_data_json
    assert body["subtitleMode"] == mode
    job = sent.value.json()["jobId"]
    state = wait_job(base, job, 60)
    assert state["status"] == "completed", state.get("error")
    pw.expect(page.get_by_role("link", name="下载 MP4")).to_be_visible()
    directory = root / ".cache/workspace/creations/jobs" / job / "result"
    pixels = run_tool(
        [
            "-i",
            str(directory / "video.mp4"),
            "-vf",
            "select='eq(n,12)+eq(n,26)+eq(n,43)',crop=1280:240:0:480",
            "-fps_mode",
            "passthrough",
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    size = 1280 * 240
    assert len(pixels) == size * 3
    assert [max(pixels[i : i + size]) > 180 for i in range(0, len(pixels), size)] == [
        mode == "burn",
        False,
        mode == "burn",
    ]
    return body, directory


def test_srt_switch_and_word_burn_share_segment_file(tmp_path):
    [red, _], _track = seed(tmp_path)
    run = red["runId"]
    digest = asyncio.run(add_speech(tmp_path, run))
    binding = {"runId": run, "resultHash": digest}
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        job = done(base, "manual-plans", projectId=PROJECT, clips=[red], game="project")["jobId"]
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(12000)
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={job}")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            page.get_by_role("tab", name="导出", exact=True).click()
            select = page.locator(".subtitle-choice")
            switch = page.get_by_label("逐词高亮预览", exact=True)
            select.select_option("burn")
            switch.check()
            page.get_by_label("词级结果任务").fill(run)
            field = page.get_by_label("词级结果校对码")
            initial, words = projection(page, lambda: field.fill(digest), "burn")
            assert initial["asrWords"] == binding and [cue["text"] for cue in words] == WORDS
            select.select_option("none")
            pw.expect(switch).to_have_count(0)
            plain, segments = projection(page, lambda: select.select_option("sidecar"), "sidecar")
            pw.expect(switch).to_have_count(0)
            sent, sidecar = render(page, base, tmp_path, "sidecar")
            for request in (plain, sent):
                assert "wordHighlights" not in request and "asrWords" not in request
            srt = (sidecar / "subtitles.srt").read_bytes()
            [cue] = parse_srt(srt.decode("utf-8"))
            [item] = segments
            assert cue.text == item["text"] == SEGMENT
            assert cue.start * 1_000_000 == item["startUs"] == 123_000
            assert cue.end * 1_000_000 == item["endUs"] == 1_876_000
            assert not (sidecar / "captions.ass").exists()
            page.get_by_role("button", name="方案预览", exact=True).click()
            resumed, latest = projection(page, lambda: select.select_option("burn"), "burn")
            pw.expect(switch).to_be_checked()
            pw.expect(field).to_have_value(digest)
            assert latest == words and resumed["asrWords"] == binding
            payload, burned = render(page, base, tmp_path, "burn")
            assert payload["wordHighlights"] and payload["asrWords"] == binding
            assert (burned / "subtitles.srt").read_bytes() == srt
            _assert_ass_preview((burned / "captions.ass").read_text(encoding="utf-8-sig"), words)
        finally:
            browser.close()
