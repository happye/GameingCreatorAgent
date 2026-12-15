"""Named chapter labels are ordinary editable P032 game name overlays."""

import asyncio
import json
import shutil
import subprocess
from urllib.parse import urlsplit

import pytest
from f_mixed_sources import FFMPEG, FFPROBE, http_json, probe_media, wait_job
from test_inspection_http import workspace
from test_narration_jobs import engine as engine
from test_studio_music_sketches_browser import timed_tone
from test_studio_pair_match_browser import seed
from test_studio_script_assembly_browser import open_assembly
from test_studio_script_first_browser import playwright

from gamingcreator.domain.creation_subtitles import parse_srt

pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
expect = playwright.expect
SCRIPT = "《red》开始。接下来是《未直命中》。"
REVISION = "/api/creation/revisions"
ASSETS = "/api/creation/overlay-assets"


def setup(root):
    tools = root / ".tools/ffmpeg/bin"
    tools.mkdir(parents=True)
    for tool in (FFMPEG, FFPROBE):
        if not tool.is_file():
            pytest.skip("本机未准备 FFmpeg 和 FFprobe")
        try:
            (tools / tool.name).hardlink_to(tool)
        except OSError:
            shutil.copy2(tool, tools / tool.name)
    asyncio.run(seed(root))


def first_cut(page, base):
    page.goto(base + "/studio?project=artifacts%2Fproject")
    page.get_by_role("tab", name="剪辑", exact=True).click()
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面", exact=True)
    dialog.get_by_label("定稿正文").fill(SCRIPT)
    dialog.get_by_role("button", name="锁定稿件并找画面").click()
    box = open_assembly(dialog, 3)
    box.get_by_role("button", name="预览自动粗剪").click()
    review = box.get_by_role("region", name="整片粗剪预览")
    expect(review).to_contain_text("排除法推测《未直命中》")
    with page.expect_response("**" + REVISION) as saved:
        review.get_by_role("button", name="采用自动粗剪并生成首版").click()
    expect(dialog).not_to_be_visible(timeout=20000)
    return saved.value.json()["jobId"]


def compare_frames(path, width, height, end):
    raw = subprocess.check_output(
        [
            str(FFMPEG),
            "-v",
            "error",
            "-i",
            str(path),
            "-vf",
            f"select='eq(n,6)+eq(n,{end})',format=rgb24",
            "-frames:v",
            "2",
            "-fps_mode",
            "passthrough",
            "-f",
            "rawvideo",
            "-",
        ],
        timeout=20,
    )
    size = width * height * 3
    assert len(raw) == size * 2
    # The default game sprite sits at the top. A flat red or blue source alone
    # cannot yield this cluster of bright, neutral pixels in that region.
    region = width * (height // 4) * 3

    def white(frame):
        values = [frame[i : i + 3] for i in range(0, region, 3)]
        return sum(min(pixel) >= 190 for pixel in values)

    assert white(raw[:size]) > 25
    assert white(raw[size:]) == 0
    assert white(raw[3 * size // 4 : size]) > 25  # Burned subtitle is in the lower region.


def assert_export(page, base, root, saved, editor):
    page.get_by_role("tab", name="导出", exact=True).click()
    page.locator(".subtitle-choice").select_option("burn")
    with page.expect_response("**/api/creation/renders") as sent:
        page.locator(".export-movie").click()
    assert sent.value.request.post_data_json["revisionJobId"] == saved
    job = sent.value.json()["jobId"]
    state = wait_job(base, job, 60)
    assert state["status"] == "completed", state.get("error")
    result = root / ".cache/workspace/creations/jobs" / job / "result"
    receipt = json.loads((result / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["frames"] == 90 and receipt["overlays"] == editor["overlays"]
    assert receipt["narration"]["selection"] == editor["narration"]
    cues = parse_srt((result / "subtitles.srt").read_text(encoding="utf-8"))
    assert [c.text for c in cues] == ["《red》开始。", "接下来是《未直命中》。"]
    video = probe_media(result / "video.mp4")["streams"][0]
    compare_frames(
        result / "video.mp4",
        video["width"],
        video["height"],
        editor["overlays"]["items"][0]["endFrame"],
    )


def test_nameplates_from_exact_script_titles_are_editable_native_overlays(
    tmp_path, monkeypatch, engine
):
    timed_tone(engine, monkeypatch)
    setup(tmp_path)
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.set_default_timeout(12000)
            seen = []
            page.on("request", lambda r: seen.append((r.method, urlsplit(r.url).path)))
            original = first_cut(page, base)
            api = "/api/creation/jobs/{}/edit?planId=manual"
            baseline = http_json(base, api.format(original))
            page.get_by_role("tab", name="叠加", exact=True).click()
            page.get_by_role("button", name="预览定稿游戏名条", exact=True).click()
            group = page.get_by_label("定稿游戏名条", exact=True)
            expect(group.locator("li")).to_have_count(1)
            expect(group.locator("li")).to_contain_text("red · 第 1 镜")
            assert ("POST", ASSETS) not in seen
            add = group.get_by_role("button", name="添加整组游戏名条")
            with page.expect_response("**" + ASSETS) as registered:
                add.click()
            assert registered.value.request.post_data_json == {
                "kind": "text",
                "preset": "game",
                "text": "red",
            }
            items = page.locator(".overlay-row")
            expect(items).to_have_count(1)
            # Group changes are one draft operation, not a write on click.
            page.get_by_role("button", name="撤销一步").click()
            expect(items).to_have_count(0)
            page.get_by_role("button", name="重做").click()
            expect(items).to_have_count(1)
            assert http_json(base, api.format(original)) == baseline
            with page.expect_response("**" + REVISION) as submitted:
                page.get_by_role("button", name="保存版本", exact=True).click()
            saved = submitted.value.json()["jobId"]
            assert wait_job(base, saved, 60)["status"] == "completed"
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={saved}")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            page.get_by_role("tab", name="叠加", exact=True).click()
            expect(items).to_have_count(1)
            editor = http_json(base, api.format(saved))
            assert all(
                editor[key] == baseline[key]
                for key in ("clips", "narration", "audioMix", "subtitleOverrides")
            )
            [label] = editor["overlays"]["items"]
            assert label["text"] == "red" and label["startFrame"] == 0
            assert label["endFrame"] == baseline["clips"][0]["outputFrames"]
            assert not any("/chapter-cards" in path for _, path in seen)
            assert engine.synthesized == 1
            assert_export(page, base, tmp_path, saved, editor)
        finally:
            browser.close()
