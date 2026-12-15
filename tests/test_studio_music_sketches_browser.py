"""Native audition, registration and rendering, using short silent footage and a tone for SAPI."""

import hashlib
import json
import math
import subprocess
import wave
from array import array

import pytest
from f_mixed_sources import FFMPEG, http_json, wait_job
from test_inspection_http import workspace
from test_narration_jobs import engine as engine
from test_studio_render_progress_browser import seed, setup_plan, voiced

from gamingcreator.infrastructure import sapi_narration

pw = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
RATE = 48000


def timed_tone(engine, monkeypatch):
    """Include measured boundaries for the fixture's 0.1 s per character."""

    async def synthesize(mode, path, context):
        output = await engine.invoke(mode, path, context)
        if mode != "synthesize":
            return output
        request = json.loads(path.read_text("utf-8"))
        offsets = []
        size = 0
        for part in request["captionParts"]:
            size += len(part) * 4410
            offsets.append(size)
        return json.dumps({"chunkEndBytes": offsets}).encode()

    monkeypatch.setattr(sapi_narration, "_invoke", synthesize)


def check_audio(result, song, original):
    receipt = json.loads((result / "receipt.json").read_bytes())
    assert receipt["music"]["mediaSha256"] == song["mediaSha256"]
    assert receipt["music"]["licenseStatus"] == "unknown"
    assert receipt["audioMix"]["bgm"] == {
        "trackId": song["trackId"],
        "trackReceiptSha256": song["trackReceiptSha256"],
        "gainDb": -12,
    }
    assert (result / "narration.txt").read_text("utf-8") == "游戏简介。"
    assert "游戏简介" in (result / "subtitles.srt").read_text("utf-8")
    pcm = subprocess.check_output(
        [str(FFMPEG), "-v", "error", "-i", str(result / "video.mp4"), "-f", "s16le", "-"],
        timeout=20,
    )
    samples = array("h", pcm)
    assert 4 * RATE <= len(samples) // 2 < 4 * RATE + 1024
    for channel in (samples[::2], samples[1::2]):
        # The voice fixture starts at frame 3. After the voice, compare to the exact
        # auditioned waveform rather than treating arbitrary non-silence as music.
        window = channel[RATE // 5 : RATE * 2 // 5]
        tone = sum(x * math.sin(2 * math.pi * 660 * i / RATE) for i, x in enumerate(window))
        assert abs(tone / len(window)) > 1000
        dry, mixed = original[RATE * 2 : RATE * 3], channel[RATE * 2 : RATE * 3]
        scale = math.sqrt(sum(x * x for x in dry) * sum(x * x for x in mixed))
        assert sum(a * b for a, b in zip(dry, mixed, strict=True)) > scale * 0.94


def register(page, base, bpm, tmp_path):
    page.get_by_label("我有权在作品中使用这首音乐").check()
    page.get_by_text("本机合成试音", exact=True).click()
    page.get_by_role("combobox", name="试音曲目").select_option(str(bpm))
    add = page.get_by_role("button", name="加入本机曲库")
    pw.expect(add).to_be_disabled()
    play = page.get_by_role("button", name="生成并试听")
    play.click()
    pw.expect(page.get_by_text("正在试听", exact=True)).to_be_visible()
    assert not http_json(base, "/api/creation/music")["tracks"]
    page.get_by_role("tab", name="镜头", exact=True).click()
    page.get_by_role("tab", name="声音", exact=True).click()
    pw.expect(play).to_be_enabled()
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith("/api/creation/music")
    ) as answer:
        add.evaluate("el => { el.click(); el.click(); }")
    assert answer.value.ok, answer.value.text()
    track = answer.value.json()
    pw.expect(page.get_by_text("本机曲库已有", exact=False)).to_be_visible()
    pw.expect(add).to_be_disabled()
    assert track["licenseStatus"] == "unknown" and str(bpm) in track["title"]
    path = tmp_path / ".cache/workspace/music" / track["trackId"] / "audio.wav"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == track["mediaSha256"]
    with wave.open(str(path)) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, RATE)
        assert wav.getnframes() == RATE * 16 * 4 * 60 // bpm
        wave_data = array("h", wav.readframes(wav.getnframes()))
        assert wave_data[0] == wave_data[-1] == 0
        assert 9000 < max(wave_data) < 32767
    return track, wave_data


@pytest.mark.parametrize("bpm", [96, 120])
def test_only_explicit_selection_mixes_the_auditioned_track(tmp_path, monkeypatch, engine, bpm):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    timed_tone(engine, monkeypatch)
    runs = seed(tmp_path)
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        parent = voiced(base, setup_plan(runs, base))
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(8000)
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={parent}")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            page.get_by_role("tab", name="声音", exact=True).click()
            selected = page.get_by_role("combobox", name="配乐", exact=True)
            pw.expect(selected).to_have_value("")
            song, original = register(page, base, bpm, tmp_path)
            pw.expect(selected).to_have_value("")
            assert len(http_json(base, "/api/creation/music")["tracks"]) == 1
            selected.select_option(song["trackId"])
            page.get_by_role("tab", name="导出", exact=True).click()
            with page.expect_response("**/api/creation/revisions") as revision:
                page.get_by_role("button", name="保存版本", exact=True).click()
            saved = revision.value.json()["jobId"]
            assert wait_job(base, saved, 20)["status"] == "completed"
            pw.expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_disabled()
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={saved}")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            page.get_by_role("tab", name="声音", exact=True).click()
            pw.expect(selected).to_have_value(song["trackId"])
            page.get_by_text("本机合成试音", exact=True).click()
            page.get_by_role("combobox", name="试音曲目").select_option(str(bpm))
            page.get_by_role("button", name="生成并试听").click()
            pw.expect(page.get_by_text("本机曲库已有", exact=False)).to_be_visible()
            pw.expect(page.get_by_role("button", name="加入本机曲库")).to_be_disabled()
            page.get_by_role("tab", name="导出", exact=True).click()
            page.locator(".subtitle-choice").select_option("sidecar")
            with page.expect_response("**/api/creation/renders") as response:
                page.locator(".export-movie").click()
            job = response.value.json()["jobId"]
            state = wait_job(base, job, 60)
            assert state["status"] == "completed", state.get("error")
            check_audio(
                tmp_path / ".cache/workspace/creations/jobs" / job / "result", song, original
            )
            assert engine.synthesized == 1
        finally:
            browser.close()
