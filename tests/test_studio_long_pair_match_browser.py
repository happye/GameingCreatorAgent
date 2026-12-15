"""Two explicit local-edit windows in a longer saved cut, with actual Studio export."""

import asyncio
import hashlib
import json
import shutil
import subprocess
from collections import Counter
from fractions import Fraction
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from f_mixed_sources import FFMPEG, FFPROBE, ROOT, http_json, run_ffmpeg, wait_job
from test_creation_audio_render import amplitude, pcm
from test_inspection_http import workspace
from test_narration_jobs import VOICE, choice
from test_narration_jobs import engine as engine
from test_overlay_composition import red_png
from test_sqlite_store import CONFIG, HASH
from test_studio_caption_editor_browser import save_captions
from test_studio_pair_match_browser import PREVIEW, PROJECT, editor, pending, snapshot

from gamingcreator.application.media import SamplingParameters
from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.creation_subtitles import parse_srt
from gamingcreator.domain.models import SemanticEvent
from gamingcreator.domain.time import SourceRange
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.overlay_assets import OverlayAssetLibrary
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

pw = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
RUN_A, RUN_B, RUN_C = "a" * 32, "b" * 32, "c" * 32
ORDER = ("起跑", "过桥", "地图", "回城", "设置", "开门", "背包", "石像", "出口")
COMMAND = "保留开头旁白，第3镜换成采集，第5镜换成潜水（等长）"
CAPTION = "保留共用邻镜的原字幕"
WINDOW_FACTS = ORDER[1:6] + ("采集木材", "潜水教学")


async def seed_long(root):
    bins = root / ".tools/ffmpeg/bin"
    bins.mkdir(parents=True)
    for binary in (FFMPEG, FFPROBE):
        shutil.copy(binary, bins / binary.name)
    project = root / PROJECT
    source_dir = root / "sources"
    source_dir.mkdir()
    processor = FfmpegMediaProcessor(ROOT)
    store = await SqliteTimelineStore.open(project)
    witnesses = {}
    try:
        for run, color, highlight, hz, descriptions in (
            (
                RUN_A,
                "red",
                "red",
                440,
                [(2, "起跑"), (6, "过桥"), (10, "回城"), (14, "开门"), (18, "石像"), (22, "出口")],
            ),
            (RUN_B, "blue", "lime", 880, [(2, "地图"), (6, "背包"), (10, "采集木材")]),
            (RUN_C, "magenta", "cyan", 550, [(2, "设置"), (10, "潜水教学")]),
        ):
            source = source_dir / (color + ".mp4")
            run_ffmpeg(
                [
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c={color}:s=160x90:r=30:d=25",
                    "-f",
                    "lavfi",
                    "-i",
                    f"sine=frequency={hz}:sample_rate=48000:duration=25",
                    "-vf",
                    f"drawbox=c={highlight}:t=fill:enable='between(t,8.5,11.5)'",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    str(source),
                ]
            )
            bundle = await processor.preprocess(
                source,
                project / "runs" / run / "media",
                SamplingParameters(interval_seconds=Fraction(1), max_width=160, max_frames=26),
                CancellationContext(run, 60),
            )
            await store.create_run(run, bundle.asset, CONFIG)
            await store.begin_stage(run, "media", HASH)
            await store.persist_media_bundle(run, bundle)
            await store.begin_stage(run, "vision", HASH)
            rows = []
            for i, (at, fact) in enumerate(descriptions):
                center = at * 1_000_000
                witnesses[fact] = bundle.images[at].evidence_id
                rows.append(
                    SemanticEvent(
                        f"{run}:{bundle.asset.media_id}:event:{i:06d}",
                        bundle.asset.media_id,
                        run,
                        SourceRange(
                            center - 1_500_000, center + 1_500_000, bundle.asset.duration_us
                        ),
                        (fact,),
                        (),
                        (witnesses[fact],),
                        "visual",
                        None,
                    )
                )
            await store.persist_timeline(run, "vision", tuple(rows), (), HASH)
            await store.complete_run(run)
    finally:
        await store.close()
    image = await OverlayAssetLibrary(root).register_png(red_png())
    overlays = {
        "schemaVersion": "creation-overlays-v1",
        "items": [
            dict(
                overlayId="d" * 32,
                kind="image",
                x=0,
                y=0,
                width=1000,
                startFrame=0,
                endFrame=10,
                fadeInFrames=0,
                fadeOutFrames=0,
                assetId=image.asset_id,
                assetReceiptSha256=image.receipt_sha256,
            ),
        ],
    }
    return witnesses, overlays


def saved_nine(base, overlays, *, voice_text="开头旁白。"):
    def post(kind, **kwargs):
        return http_json(base, "/api/creation/" + kind, {"requestId": uuid4().hex, **kwargs})

    def run(kind, **kwargs):
        job = wait_job(base, post(kind, **kwargs)["jobId"])
        assert job["status"] == "completed", job.get("error")
        return job["jobId"]

    brief = dict(
        game="project",
        contentType="highlight",
        platforms=["bilibili"],
        targetDuration=60,
        objective="九镜合成对照",
        audience="新手",
        tone="清楚",
        mandatoryTopics=[],
        exclude=[],
    )
    work = post("works", projectId=PROJECT)["work"]["workId"]
    plan = run(
        "plans",
        workId=work,
        projectId=PROJECT,
        runIds=[RUN_A, RUN_B, RUN_C],
        brief=brief,
        template="chronological",
        fps=30,
    )
    voice = post("narrations", projectId=PROJECT, text=voice_text, voiceId=VOICE.voice_id)
    voice = wait_job(base, voice["jobId"])
    assert voice["status"] == "completed"
    before = editor(base, plan)
    by_fact = {c["scriptDraft"]: c for c in before["clips"]}
    clips = [
        {
            **{key: by_fact[fact][key] for key in ("clipId", "startUs", "endUs")},
            "speed": {"numerator": 1, "denominator": 1},
            "transitionIn": {"type": "cut", "frames": 0},
        }
        for fact in ORDER
    ]
    protected = sorted(["first", f"clip:{clips[3]['clipId']}", f"clip:{clips[6]['clipId']}"])
    arranged = run(
        "revisions",
        parentJobId=plan,
        planId="chronological",
        revisionGuard="new",
        expectedParentReceiptSha256=before["expectedParentReceiptSha256"],
        clips=clips,
        narration=choice(voice, start=9),
        overlays=overlays,
        subtitleOverrides=[{"clipId": clips[3]["clipId"], "text": CAPTION}],
    )
    return run(
        "revisions",
        parentJobId=arranged,
        planId="chronological",
        revisionGuard="new",
        expectedParentReceiptSha256=editor(base, arranged)["expectedParentReceiptSha256"],
        clips=clips,
        versionProtection=protected,
    )


def open_nine(page, base, job):
    page.goto(f"{base}/studio?project=artifacts%2Fproject&job={job}")
    pw.expect(page.locator('section[aria-label="方案时间轴"] .clip')).to_have_count(9)
    page.get_by_role("tab", name="剪辑", exact=True).click()


def preview(page, command=COMMAND):
    page.get_by_label("一句话修改镜头", exact=True).fill(command)
    page.locator(".dock.assistant").get_by_role("button", name="预览改动").click()


def pending_record(page):
    [key] = pending(page)
    return json.loads(page.evaluate("(key) => localStorage.getItem(key)", key))["payload"]


def verify_render(page, base, job, root, old):
    page.get_by_role("tab", name="导出", exact=True).click()
    page.locator(".subtitle-choice").select_option("sidecar")
    with page.expect_response("**/api/creation/renders") as response:
        page.locator(".export-movie").click()
    accepted = response.value.json()
    assert response.value.ok and accepted["jobId"]
    completed = wait_job(base, accepted["jobId"], timeout=120)
    assert completed["status"] == "completed", completed
    files = root / ".cache/workspace/creations/jobs" / accepted["jobId"] / "result"
    video = files / "video.mp4"
    srt = files / "subtitles.srt"
    receipt = json.loads((files / "receipt.json").read_bytes())
    assert receipt["frames"] == 810 and receipt["videoDuration"] == "27"
    assert receipt["audioStartSeconds"] == "0.000000"
    assert receipt["narration"]["selection"]["startFrame"] == old["narration"]["startFrame"] == 9
    assert receipt["narration"]["selection"]["gainDb"] == old["narration"]["gainDb"] == -6
    assert receipt["files"]["video.mp4"] == hashlib.sha256(video.read_bytes()).hexdigest()
    assert receipt["files"]["subtitles.srt"] == hashlib.sha256(srt.read_bytes()).hexdigest()
    assert receipt["overlays"] == old["overlays"]
    cues = parse_srt(srt.read_text(encoding="utf-8"))
    # The SAPI stand-in returns no sentence timing. Studio must not invent
    # a narrator cue; the inherited neighbour's real SRT cue stays exact.
    assert [(c.start, c.end, c.text) for c in cues] == [(Fraction(9), Fraction(12), CAPTION)]
    probe = json.loads(
        subprocess.check_output(
            [
                str(FFPROBE),
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=time_base:frame=pts",
                "-of",
                "json",
                str(video),
            ]
        )
    )
    tb = Fraction(probe["streams"][0]["time_base"])
    assert [f["pts"] * tb for f in probe["frames"]] == [Fraction(i, 30) for i in range(810)]
    rgb = subprocess.check_output(
        [
            str(FFMPEG),
            "-v",
            "error",
            "-i",
            str(video),
            "-vf",
            "scale=1:1",
            "-pix_fmt",
            "rgb24",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    assert len(rgb) == 810 * 3
    # Only the two ordered targets use their own source highlight; other slots
    # keep their saved colours and durations.
    actual = [tuple(v > 128 for v in rgb[i : i + 3]) for i in range(0, len(rgb), 3)]
    palette = dict(
        R=(True, False, False),
        G=(False, True, False),
        C=(False, True, True),
        B=(False, False, True),
    )
    assert actual == [palette[c] for c in "RRGRCRBRR" for _ in range(90)]
    samples = pcm(video)
    assert abs(len(samples) - 27 * 48000) <= 1024
    for i, hz in enumerate((440, 440, 880, 440, 550, 440, 880, 440, 440)):
        assert amplitude(samples, hz, i * 3 + 1, i * 3 + 2) > 0.045
    assert amplitude(samples, 660, 0.35, 0.65) > 0.1
    assert amplitude(samples, 660, 1, 2) < 0.005
    print(
        "nine-shot export",
        receipt["frames"],
        receipt["videoDuration"],
        receipt["files"]["video.mp4"],
        receipt["files"]["subtitles.srt"],
    )


def test_nine_shot_two_sources_shared_witness_and_native_export(tmp_path, monkeypatch, engine):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    witnesses, overlays = asyncio.run(seed_long(tmp_path))
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        parent = saved_nine(base, overlays)
        old = editor(base, parent)
        root_before = snapshot(tmp_path)
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(12000)
            posts, frames = [], []
            page.on(
                "request",
                lambda req: (
                    posts.append((urlsplit(req.url).path, req.post_data_json))
                    if req.method == "POST"
                    else None
                ),
            )
            page.on(
                "request",
                lambda req: (
                    frames.extend(parse_qs(urlsplit(req.url).query).get("id", []))
                    if urlsplit(req.url).path == "/api/evidence" and req.resource_type == "fetch"
                    else None
                ),
            )
            open_nine(page, base, parent)
            dock = page.locator(".dock.assistant")
            msg = dock.locator(".dock-msg")
            save = page.get_by_role("button", name="保存版本", exact=True)
            for bad, error in (
                (COMMAND.replace("第3镜", "第4镜"), "两个不相邻"),
                (COMMAND.replace("第3镜", "第1镜"), "双镜等长"),
                (COMMAND.replace("第5镜", "第9镜"), "不支持首尾镜"),
                (COMMAND.replace("第5镜", "第7镜"), "第 7 镜受保护"),
            ):
                preview(page, bad)
                pw.expect(msg).to_contain_text(error)
                pw.expect(save).to_be_disabled()
                assert not posts and not pending(page)
            frames.clear()
            preview(page)
            consent = dock.get_by_role("checkbox")
            pw.expect(dock.get_by_text("已核对第 3、5 镜等长替换")).to_be_visible()
            pw.expect(msg).to_contain_text("8.500–11.500")
            assert Counter(frames) == Counter(witnesses[f] for f in WINDOW_FACTS)
            assert pending_record(page)["secondOrdinal"] == 5
            assert len(posts) == 1 and len(posts[0][1]["replacements"]) == 2
            consent.check()

            def alter_shared(route):
                if parse_qs(urlsplit(route.request.url).query).get("id") != [witnesses["回城"]]:
                    route.continue_()
                    return
                original = route.fetch()
                route.fulfill(response=original, body=original.body() + b"\x01")

            page.route("**/api/evidence?*", alter_shared)
            dock.get_by_role("button", name="应用", exact=True).click()
            pw.expect(msg).to_contain_text("原画面或版本已变化")
            assert len(posts) == 1 and pending(page) and snapshot(tmp_path) == root_before
            page.unroute("**/api/evidence?*", alter_shared)

            # A restored preview rechecks evidence and requires consent again.
            open_nine(page, base, parent)
            frames.clear()
            dock.get_by_role("button", name="重新核对换镜预览").click()
            apply = dock.get_by_role("button", name="应用", exact=True)
            pw.expect(apply).to_be_disabled()
            pw.expect(consent).not_to_be_checked()
            assert Counter(frames) == Counter(witnesses[f] for f in WINDOW_FACTS)
            consent.check()
            apply.click()
            pw.expect(msg).to_contain_text("仅已修改本机第 3、5 镜草稿")
            pw.expect(save).to_be_enabled()
            assert not pending(page) and snapshot(tmp_path) == root_before
            assert [url for url, _ in posts] == [PREVIEW] * 3
            assert posts[0][1] == posts[1][1] == posts[2][1]
            revised_job = save_captions(page)
            revised = editor(base, revised_job)
            assert editor(base, parent) == old
            assert len([url for url, _ in posts if url == "/api/creation/revisions"]) == 1
            for key in (
                "narration",
                "audioMix",
                "subtitleOverrides",
                "overlays",
                "versionProtection",
            ):
                assert old[key] == revised[key]
            for i, row in enumerate(revised["clips"]):
                if i in (2, 4):
                    assert row["runId"] == (RUN_B if i == 2 else RUN_C)
                    assert (row["startUs"], row["endUs"]) == (8_500_000, 11_500_000)
                    assert row["outputStartFrame"] == i * 90 and row["outputFrames"] == 90
                else:
                    assert row == old["clips"][i]
            verify_render(page, base, revised_job, tmp_path, old)
            assert engine.synthesized == 1
            current = snapshot(tmp_path)
            assert all(current[f] == digest for f, digest in root_before.items())
        finally:
            browser.close()


def test_same_bytes_across_runs_and_independent_source_clocks(tmp_path):
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(base + "/studio")
            assert page.evaluate("""async () => {
                const {pairSourceConflict:conflict} = await import('/assets/studio/crosscut_bridge.js');
                const a = {candidateId:"ca", runId:"ra", eventId:"e", sourceSha256:"one", startUs:10, endUs:30};
                const b = {candidateId:"cb", runId:"rb", eventId:"other", sourceSha256:"one", startUs:20, endUs:40};
                return conflict(a,b)
                    && !conflict(a,{...b,startUs:30})
                    && !conflict(a,{...b,sourceSha256:"two",startUs:10,endUs:30})
                    && conflict(a,{...b,sourceSha256:"two",candidateId:"ca"})
                    && conflict(a,{...b,runId:"ra",eventId:"e",startUs:40,endUs:50});
            }""")
        finally:
            browser.close()
