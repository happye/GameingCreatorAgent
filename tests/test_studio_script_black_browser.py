"""A saved real P010 report can move one unproven rough-cut shot."""

import asyncio
import hashlib
import json
import shutil
import subprocess
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from f_mixed_sources import FFMPEG, FFPROBE, http_json, probe_media, run_ffmpeg, wait_job
from test_narration_jobs import engine as engine
from test_studio_music_sketches_browser import timed_tone
from test_studio_prepared_ocr_browser import PROJECT, prepared_source, pw, workspace
from test_studio_script_assembly_browser import open_assembly
from test_studio_script_first_browser import MANUAL_PLAN, NARRATIONS

from gamingcreator.domain.creation_subtitles import parse_srt
from gamingcreator.ui.shots import shot_cache_path

pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
REPORT = "/api/shot-boundaries"
SCRIPT = "第一句。第二句。"


def black_source(root):
    tools = root / ".tools/ffmpeg/bin"
    tools.mkdir(parents=True)
    for file in (FFMPEG, FFPROBE):
        if not file.is_file():
            pytest.skip("本机未准备 FFmpeg 和 FFprobe")
        try:
            (tools / file.name).hardlink_to(file)
        except OSError:
            shutil.copy2(file, tools / file.name)
    footage = root / "footage"
    footage.mkdir()
    source = footage / "black.mp4"
    run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=160x90:r=30:d=3",
            "-vf",
            "drawbox=c=black:t=fill:enable='between(n,27,33)',"
            "drawbox=c=green:t=fill:enable='gte(n,34)'",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(source),
        ]
    )
    run = uuid4().hex
    asyncio.run(prepared_source(root, source, run))
    return run, source


def use_rough_cut(page, base):
    page.goto(base + "/studio")
    page.get_by_role("tab", name="剪辑", exact=True).click()
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面", exact=True)
    dialog.get_by_label("定稿正文").fill(SCRIPT)
    dialog.get_by_role("button", name="锁定稿件并找画面").click()
    box = open_assembly(dialog, 2)
    return dialog, box


def verify_render(page, base, root, revision):
    page.get_by_role("tab", name="导出", exact=True).click()
    page.locator(".subtitle-choice").select_option("sidecar")
    with page.expect_response("**/api/creation/renders") as sent:
        page.locator(".export-movie").click()
    assert sent.value.request.post_data_json["revisionJobId"] == revision
    job = sent.value.json()["jobId"]
    status = wait_job(base, job, 60)
    assert status["status"] == "completed", status.get("error")
    result = root / ".cache/workspace/creations/jobs" / job / "result"
    receipt = json.loads((result / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["frames"] == 60
    video, audio = probe_media(result / "video.mp4")["streams"]
    assert int(video["nb_frames"]) == 60 and audio["codec_name"] == "aac"
    pixel = subprocess.check_output(
        [
            str(FFMPEG),
            "-v",
            "error",
            "-i",
            str(result / "video.mp4"),
            "-vf",
            "select='eq(n,12)',scale=1:1,format=rgb24",
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-",
        ],
        timeout=20,
    )
    r, g, b = pixel
    assert g > 100 and r < 20 and b < 20  # Frame 12 now begins on green, not black.
    cues = parse_srt((result / "subtitles.srt").read_text(encoding="utf-8"))
    assert [(float(c.start), float(c.end), c.text) for c in cues] == [
        (0, 0.4, "第一句。"),
        (0.4, 0.8, "第二句。"),
    ]
    assert (result / "narration.txt").read_text(encoding="utf-8") == SCRIPT


def test_rough_cut_moves_one_shot_from_saved_black_report(tmp_path, monkeypatch, engine):
    timed_tone(engine, monkeypatch)
    run, media = black_source(tmp_path)
    cache = shot_cache_path(tmp_path, tmp_path / PROJECT, run)
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        report = http_json(base, "/api/detect-shots", {"project": PROJECT, "run": run})
        assert report["blackIntervals"] == [{"startUs": 900_000, "endUs": 1_133_333}]
        original = cache.read_bytes()
        before = hashlib.file_digest(media.open("rb"), "sha256").hexdigest()
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(12000)
            requests = []
            page.on("request", lambda r: requests.append((r.method, urlsplit(r.url).path)))
            dialog, box = use_rough_cut(page, base)
            preview = box.get_by_role("button", name="预览自动粗剪")
            review = box.get_by_role("region", name="整片粗剪预览")
            inherited_reads = requests.count(("GET", REPORT))
            preview.click()
            pw.expect(review.locator("li").nth(1)).to_contain_text("0.900–1.300 秒")
            baseline = review.locator("li").all_text_contents()
            assert requests.count(("GET", REPORT)) == inherited_reads
            box.get_by_label("避让一处已标黑场").check()
            pw.expect(review).not_to_be_visible()
            preview.click()
            message = review.get_by_label("黑场避让结果")
            pw.expect(message).to_contain_text("第 2 镜避开 0.233 秒已标黑场")
            assert requests.count(("GET", REPORT)) == inherited_reads + 1
            pw.expect(message).to_contain_text("0.900–1.300 秒 →")
            pw.expect(review.locator("li").nth(1)).to_contain_text("1.133–1.533 秒")
            after = review.locator("li").all_text_contents()
            assert after[:1] + after[2:] == baseline[:1] + baseline[2:]
            approve = review.get_by_role("button", name="采用自动粗剪并生成首版")
            # If the report vanished between preview and confirmation, don't publish another cut.
            old = cache.with_suffix(".saved")
            cache.rename(old)
            approve.click()
            pw.expect(dialog.get_by_text("画面或配音与预览不一致", exact=False)).to_be_visible()
            assert [path for method, path in requests if method == "POST"] == [NARRATIONS]
            preview.click()
            pw.expect(message).to_contain_text("没有可用报告，镜头未改")
            assert review.locator("li").all_text_contents() == baseline
            old.rename(cache)
            preview.click()
            pw.expect(message).to_contain_text("第 2 镜避开")
            with (
                page.expect_response("**" + MANUAL_PLAN) as plan,
                page.expect_response("**/api/creation/revisions") as version,
            ):
                approve.click()
            request = plan.value.request.post_data_json
            clips = request["clips"]
            assert [(c["startUs"], c["endUs"]) for c in clips] == [
                (250_000, 650_000),
                (1_133_333, 1_533_333),
                (1_550_000, 2_750_000),
            ]
            assert {c["runId"] for c in clips} == {run}
            assert {c["sourceSha256"] for c in clips} == {before}
            assert request["scriptOrigin"]["methods"] == ["duration"] * 3
            assert engine.synthesized == 1
            pw.expect(dialog).not_to_be_visible()
            verify_render(page, base, tmp_path, version.value.json()["jobId"])
            posts = [path for method, path in requests if method == "POST"]
            assert posts[:3] == [NARRATIONS, MANUAL_PLAN, "/api/creation/revisions"]
            assert set(posts[3:]) <= {"/api/creation/job-name", "/api/creation/renders"}
            assert cache.read_bytes() == original
            assert hashlib.file_digest(media.open("rb"), "sha256").hexdigest() == before
        finally:
            browser.close()
