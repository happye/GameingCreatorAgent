"""Only already-registered audio streams are described in Studio timeline handoffs."""

import asyncio
import hashlib
import json
import shutil
import wave
import xml.etree.ElementTree as ET
from fractions import Fraction
from io import BytesIO
from math import log10
from uuid import uuid4
from zipfile import ZipFile

import pytest
from f_mixed_sources import (
    FFMPEG,
    FFPROBE,
    http_json,
    probe_media,
    run_ffmpeg,
)
from test_inspection_http import workspace
from test_music_library import register
from test_narration_jobs import VOICE, choice
from test_narration_jobs import engine as engine
from test_sqlite_store import CONFIG, HASH
from test_studio_render_progress_browser import done

from gamingcreator.application.media import SamplingParameters
from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.music_library import MusicLibrary
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

pw = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
PROJECT = "artifacts/project"


def seed(root, *, both_audible=False):
    tools = root / ".tools/ffmpeg/bin"
    tools.mkdir(parents=True)
    for executable in (FFMPEG, FFPROBE):
        if not executable.is_file():
            pytest.skip("本机未准备项目内的 FFmpeg 和 FFprobe")
        try:
            (tools / executable.name).hardlink_to(executable)
        except OSError:
            shutil.copy2(executable, tools / executable.name)
    footage = root / "footage"
    footage.mkdir()
    sources = []
    for color in ("red", "green"):
        target = footage / (color + ".mp4")
        tone = (
            [
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={440 if color == 'red' else 660}:duration=2",
                "-ac",
                "2",
            ]
            if color == "red" or both_audible
            else []
        )
        run_ffmpeg(
            [
                "-f",
                "lavfi",
                "-i",
                f"color=c={color}:s=160x90:r=30:d=2",
                *tone,
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(target),
            ]
        )
        assert any(s["codec_type"] == "audio" for s in probe_media(target)["streams"]) == bool(tone)
        sources.append({"path": target, "name": target.name, "facts": ("游戏画面",)})
    music = footage / "独立配乐.wav"
    run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=1", str(music)])
    track = register(MusicLibrary(root), music)
    return asyncio.run(register_sources(root, sources)), track


async def register_sources(root, sources):
    project = root / PROJECT
    store = await SqliteTimelineStore.open(project)
    try:
        clips = []
        for source in sources:
            run = uuid4().hex
            bundle = await FfmpegMediaProcessor(root).preprocess(
                source["path"],
                project / "runs" / run / "media",
                SamplingParameters(interval_seconds=Fraction(1), max_width=160, max_frames=5),
                CancellationContext(run, 45),
            )
            await store.create_run(run, bundle.asset, CONFIG)
            await store.begin_stage(run, "media", HASH)
            await store.persist_media_bundle(run, bundle)
            clips.append(
                {
                    "runId": run,
                    "sourceSha256": bundle.asset.sha256,
                    "startUs": 0,
                    "endUs": 2_000_000,
                }
            )
        return clips
    finally:
        await store.close()


def create_revision(base, sources, track, *, silent_only=False, retimed=False):
    runs = sources[1:] if silent_only else sources
    if retimed:
        runs = [
            sources[0],
            {**sources[1], "endUs": 1_000_000},
            {**sources[0], "startUs": 500_000, "endUs": 1_500_000},
        ]
    plan = done(base, "manual-plans", projectId=PROJECT, clips=runs, game="project")["jobId"]
    editor = http_json(base, f"/api/creation/jobs/{plan}/edit?planId=manual")
    clips = [
        {
            **{key: c[key] for key in ("clipId", "startUs", "endUs")},
            "speed": {"numerator": 1, "denominator": 1},
            "transitionIn": {"type": "cut", "frames": 0},
        }
        for c in editor["clips"]
    ]
    assert len(clips) == len(runs)
    if retimed:
        clips[1]["speed"] = {"numerator": 1, "denominator": 2}
        clips[1]["transitionIn"] = {"type": "crossfade", "frames": 7}
        clips[2]["transitionIn"] = {"type": "crossfade", "frames": 6}
    voice = done(base, "narrations", projectId=PROJECT, text="开头旁白。", voiceId=VOICE.voice_id)
    return done(
        base,
        "revisions",
        parentJobId=plan,
        planId="manual",
        clips=clips,
        expectedParentReceiptSha256=editor["expectedParentReceiptSha256"],
        revisionGuard="new",
        narration=choice(voice, duck="off"),
        subtitleOverrides=[{"clipId": clips[-1]["clipId"], "text": "这段录像没有原声"}],
        audioMix={
            "sourceGainDb": -6,
            "ducking": "off",
            "sourceEnvelope": [{"frame": 6, "gainDb": -2}, {"frame": 30, "gainDb": -4}],
            "bgm": {
                "trackId": track.track_id,
                "trackReceiptSha256": track.receipt_sha256,
                "gainDb": -16,
            },
        },
    )["jobId"]


def download_timelines(page, base, revision):
    page.set_default_timeout(12000)
    page.goto(f"{base}/studio?project=artifacts%2Fproject&job={revision}")
    page.get_by_role("tab", name="剪辑", exact=True).click()
    page.get_by_role("tab", name="导出", exact=True).click()
    pw.expect(
        page.get_by_text("OTIO 和 Premiere XML 也不引用已确认缺失的原声轨", exact=False)
    ).to_be_visible()
    with page.expect_download() as event:
        page.get_by_role("button", name="下载 FCPXML", exact=True).click()
    direct = event.value.path().read_bytes()
    with page.expect_download() as event:
        page.get_by_role("button", name="下载 OTIO", exact=True).click()
    interchange = event.value.path().read_bytes()
    with page.expect_download() as event:
        page.get_by_role("button", name="下载 Premiere XML", exact=True).click()
    return direct, interchange, event.value.path().read_bytes()


def read_ui(page, base, revision):
    direct, interchange, premiere = download_timelines(page, base, revision)
    page.locator(".subtitle-choice").select_option("sidecar")
    page.locator(".export-movie").click()
    pw.expect(page.get_by_role("link", name="下载 MP4")).to_be_visible(timeout=45000)
    with page.expect_download(timeout=30000) as event:
        page.get_by_role("button", name="下载成片混音交接包", exact=True).click()
    return direct, interchange, premiere, event.value.path()


def assert_bundle(files, direct, *, silent_only):
    assert files.testzip() is None
    manifest = json.loads(files.read("manifest.json"))
    automation = json.loads(files.read("mix-automation.json"))
    assert automation["nativeAutomationExported"] is (not silent_only)
    assert ("nativeSourceEnvelope" in automation) is (not silent_only)
    assert manifest["audioAutomation"]["importVerified"] is False
    assert (
        manifest["referenceMix"]["sha256"]
        == hashlib.sha256(files.read("mix-reference.wav")).hexdigest()
    )
    assert "这段录像没有原声" in files.read("subtitles.srt").decode("utf-8")
    documents = (direct, files.read("timeline.fcpxml"), files.read("timeline-mix.fcpxml"))
    digests = [hashlib.sha256(data).hexdigest() for data in documents]
    assert len(set(digests)) == 3
    roots = [ET.fromstring(data) for data in documents]
    for index, root in enumerate(roots):
        dry = index < 2
        assets = {a.get("name"): a for a in root.findall("./resources/asset")}
        assert assets["green.mp4"].get("hasAudio") == "0"
        if not silent_only:
            assert assets["red.mp4"].get("hasAudio") == "1"
        assert ("Narration (dry)" in assets) is dry
        assert ("测试音调" in assets) is dry
        assert root.find(".//sequence").get("duration") == ("2s" if silent_only else "4s")
        clips = {c.get("ref"): c for c in root.findall(".//spine/asset-clip")}
        silent = clips[assets["green.mp4"].get("id")]
        assert silent.get("srcEnable") == "video"
        assert silent.find("adjust-volume") is None and silent.find("audio-channel-source") is None
        assert "这段录像没有原声" in "".join(root.itertext())
        if not silent_only:
            voiced = clips[assets["red.mp4"].get("id")]
            assert (voiced.find("audio-channel-source") is not None) is dry
            keys = [(key.get("time"), key.get("value")) for key in voiced.findall(".//keyframe")]
            assert keys == (
                [("0s", "-8dB"), ("1/5s", "-8dB"), ("1s", "-10dB"), ("2s", "-10dB")] if dry else []
            )
        assert bool(root.findall(".//asset-clip[@ref='dry-mix']")) is not dry
    print("FCPXML SHA256 (direct / dry / mix)", *digests)


def assert_otio(files, interchange, *, silent_only):
    docs = [interchange, files.read("timeline.otio"), files.read("timeline-mix.otio")]
    for index, document in enumerate(docs):
        timeline = json.loads(document)
        tracks = timeline["tracks"]["children"]
        picture = tracks[0]
        assert [clip["source_range"]["duration"]["value"] for clip in picture["children"]] == (
            [60] if silent_only else [60, 60]
        )
        assert "这段录像没有原声" in json.dumps(tracks, ensure_ascii=False)
        originals = [t for t in tracks if t["name"] == "A1"]
        assert bool(originals) is (index < 2 and not silent_only)
        if originals:
            sound, gap = originals[0]["children"]
            assert sound["media_references"]["DEFAULT_MEDIA"]["target_url"].endswith("red.mp4")
            assert gap["OTIO_SCHEMA"] == "Gap.1" and "media_references" not in gap
            assert gap["source_range"]["duration"]["value"] == 60
            assert gap["source_range"]["duration"]["rate"] == 30
        additional = [t for t in tracks if t["kind"] == "Audio" and t["name"] != "A1"]
        assert [t["name"] for t in additional] == (
            ["Narration (dry)", "Music (dry)"] if index < 2 else ["Rendered reference mix"]
        )


def assert_premiere(files, premiere, *, silent_only):
    docs = [premiere, files.read("timeline-premiere.xml"), files.read("timeline-mix-premiere.xml")]
    for index, data in enumerate(docs):
        root = ET.fromstring(data)
        frames = 60 if silent_only else 120
        assert root.findtext("./sequence/duration") == str(frames)
        assert "这段录像没有原声" in [row.text for row in root.findall("./sequence/marker/name")]
        assets = {
            f.findtext("name"): f
            for f in root.findall("./sequence/media/video/track/clipitem/file")
        }
        assert assets["green.mp4"].find("media/audio") is None
        assert assets["green.mp4"].find("media/video") is not None
        if not silent_only:
            assert assets["red.mp4"].find("media/audio") is not None
        tracks = root.findall("./sequence/media/audio/track")
        if index == 2:
            (mix,) = tracks
            clip = mix.find("clipitem")
            assert clip.findtext("file/pathurl") == "mix-reference.wav"
            assert clip.findtext("end") == str(frames)
            continue
        if not silent_only:
            (original,) = tracks.pop(0).findall("clipitem")
            assert original.find("file").get("id") == assets["red.mp4"].get("id")
            assert original.findtext("start") == "0" and original.findtext("end") == "60"
        voice, music = tracks
        assert voice.findtext("clipitem/name") == "Narration (dry)"
        assert len(music.findall("clipitem")) == frames // 30
        assert music.findall("clipitem")[-1].findtext("end") == str(frames)


@pytest.mark.parametrize("silent_only", [False, True])
def test_fcpxml_workbench_handoff_does_not_invent_source_audio(tmp_path, engine, silent_only):
    runs, track = seed(tmp_path)
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        revision = create_revision(base, runs, track, silent_only=silent_only)
        protected = [
            *(tmp_path / "footage").iterdir(),
            tmp_path / PROJECT / "timeline.sqlite3",
            tmp_path / ".cache/workspace/creations/jobs" / revision / "result/receipt.json",
        ]
        before = [hashlib.sha256(path.read_bytes()).hexdigest() for path in protected]
        browser = runtime.chromium.launch(headless=True)
        try:
            direct, interchange, premiere, bundle = read_ui(
                browser.new_page(accept_downloads=True), base, revision
            )
            with ZipFile(bundle) as archive:
                assert_bundle(archive, direct, silent_only=silent_only)
                assert_otio(archive, interchange, silent_only=silent_only)
                assert_premiere(archive, premiere, silent_only=silent_only)
        finally:
            browser.close()
        assert [hashlib.sha256(path.read_bytes()).hexdigest() for path in protected] == before
        assert engine.synthesized == 1


def test_workbench_retained_audio_starts_on_its_own_cut_after_retimed_silent_middle(
    tmp_path, engine
):
    runs, track = seed(tmp_path)
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        revision = create_revision(base, runs, track, retimed=True)
        browser = runtime.chromium.launch(headless=True)
        try:
            _, otio, premiere, bundle = read_ui(
                browser.new_page(accept_downloads=True), base, revision
            )
            with ZipFile(bundle) as archive:
                assert archive.testzip() is None
                manifest = json.loads(archive.read("manifest.json"))
                reference = archive.read("mix-reference.wav")
                assert manifest["referenceMix"]["sha256"] == hashlib.sha256(reference).hexdigest()
                # The real package extractor still requires continuous decoded AAC PTS.
                with wave.open(BytesIO(reference), "rb") as wav:
                    assert wav.getparams()[:4] == (2, 3, 48_000, 137 * 1600)
        finally:
            browser.close()

    video, *tracks = json.loads(otio)["tracks"]["children"]
    assert [row["OTIO_SCHEMA"] for row in video["children"]] == [
        "Clip.2",
        "Transition.1",
        "Clip.2",
        "Transition.1",
        "Clip.2",
    ]
    middle = video["children"][2]
    assert middle["effects"][0]["time_scalar"] == 0.5
    assert middle["media_references"]["DEFAULT_MEDIA"]["target_url"].endswith("green.mp4")
    assert [t["name"] for t in tracks if t["kind"] == "Audio"] == [
        "A1",
        "Narration (dry)",
        "Music (dry)",
    ]
    children = tracks[0]["children"]
    assert [c["source_range"]["duration"]["value"] for c in children] == [57, 53, 27]
    assert [c["OTIO_SCHEMA"] for c in children] == ["Clip.2", "Gap.1", "Clip.2"]
    assert "media_references" not in children[1]

    root = ET.fromstring(premiere)
    assert root.findtext("./sequence/duration") == "137"
    pictures = root.find("./sequence/media/video/track")
    assert len(pictures.findall("transitionitem")) == 2
    assert pictures.find("./clipitem[@id='clip-2']/file/media/audio") is None
    original, voice, music = root.findall("./sequence/media/audio/track")
    assert [
        (c.get("id"), c.findtext("start"), c.findtext("end")) for c in original.findall("clipitem")
    ] == [("audio-1", "0", "57"), ("audio-3", "110", "137")]
    assert voice.findtext("clipitem/name") == "Narration (dry)"
    assert music.findall("clipitem")[-1].findtext("end") == "137"
    assert engine.synthesized == 1


def test_workbench_retimed_original_volume_stays_on_output_clock(tmp_path):
    runs, _ = seed(tmp_path, both_audible=True)
    points = [
        {"frame": 0, "gainDb": -4},
        {"frame": 15, "gainDb": -14},
        {"frame": 37, "gainDb": -22},
        {"frame": 44, "gainDb": -26},
    ]
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            for label, envelope in (("control", {}), ("curve", {"sourceEnvelope": points})):
                plan = done(base, "manual-plans", projectId=PROJECT, clips=runs, game="project")[
                    "jobId"
                ]
                editor = http_json(base, f"/api/creation/jobs/{plan}/edit?planId=manual")
                clips = [
                    {
                        "clipId": clip["clipId"],
                        "startUs": 500_000,
                        "endUs": end,
                        "speed": {"numerator": speed[0], "denominator": speed[1]},
                        "transitionIn": {"type": "cut", "frames": 0},
                    }
                    for clip, end, speed in zip(
                        editor["clips"], (1_000_000, 1_500_000), ((1, 2), (2, 1)), strict=True
                    )
                ]
                revision = done(
                    base,
                    "revisions",
                    parentJobId=plan,
                    planId="manual",
                    clips=clips,
                    expectedParentReceiptSha256=editor["expectedParentReceiptSha256"],
                    revisionGuard="new",
                    audioMix={"bgm": None, "sourceGainDb": -3, "ducking": "off", **envelope},
                )["jobId"]
                page = browser.new_page(accept_downloads=True)
                direct, otio, premiere, bundle = read_ui(page, base, revision)
                pw.expect(
                    page.get_by_text(
                        "仅有原声、剪口对齐整帧的变速直切，FCPXML 也可写入。", exact=False
                    )
                ).to_be_visible()
                for ext, data in (("fcpxml", direct), ("otio", otio), ("xml", premiere)):
                    (tmp_path / f"{label}.{ext}").write_bytes(data)
                shutil.copyfile(bundle, tmp_path / f"{label}.zip")
        finally:
            browser.close()

    with (
        ZipFile(tmp_path / "curve.zip") as archive,
        ZipFile(tmp_path / "control.zip") as control,
    ):
        assert archive.testzip() is None
        reference = archive.read("mix-reference.wav")
        fixed = control.read("mix-reference.wav")
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["referenceMix"]["sha256"] == hashlib.sha256(reference).hexdigest()
        print(
            "Reference WAV SHA256 (curve / static)",
            hashlib.sha256(reference).hexdigest(),
            hashlib.sha256(fixed).hexdigest(),
        )
        with (
            wave.open(BytesIO(reference), "rb") as rendered,
            wave.open(BytesIO(fixed), "rb") as flat,
        ):
            assert rendered.getparams()[:4] == flat.getparams()[:4] == (2, 3, 48_000, 72_000)
            for frame, expected in ((6, -8.0), (24, -17.27273), (34, -20.90909), (42, -24.85714)):
                energies = []
                for wav in (rendered, flat):
                    wav.setpos(frame * 1600 - 480)
                    data = wav.readframes(960)
                    energies.append(
                        sum(
                            int.from_bytes(data[i : i + 3], "little", signed=True) ** 2
                            for i in range(0, len(data), 3)
                        )
                    )
                gain_db = 10 * log10(energies[0] / energies[1])
                assert gain_db == pytest.approx(expected, abs=0.75)
                print(f"Reference frame {frame}: {gain_db:.4f} dB relative to static mix")

        payload = json.loads(archive.read("mix-automation.json"))
        assert payload["nativeAutomationExported"] is True
        assert payload["nativeSourceEnvelope"] == {
            "file": "timeline.fcpxml",
            "target": "dry-source",
            "includesStaticGain": True,
            "importVerified": False,
        }
        assert archive.read("timeline-mix.fcpxml") == control.read("timeline-mix.fcpxml")
        for name in ("timeline-premiere.xml", "timeline.otio"):
            assert archive.read(name) == control.read(name)
        direct = (tmp_path / "curve.fcpxml").read_bytes()
        for doc in (direct, archive.read("timeline.fcpxml")):
            root = ET.fromstring(doc)
            control_root = ET.fromstring((tmp_path / "control.fcpxml").read_bytes())
            original = control_root.findall(".//spine/asset-clip")
            spans = root.findall(".//spine/clip")
            assert len(spans) == len(original) == 2
            for index, (span, prior) in enumerate(zip(spans, original, strict=True)):
                assert span.attrib == {
                    "name": prior.attrib["name"],
                    "offset": f"{index}s",
                    "start": "0s",
                    "duration": ("1s", "1/2s")[index],
                }
                volume, child = list(span)
                assert volume.tag == "adjust-volume" and child.tag == "asset-clip"
                assert child.attrib == {**prior.attrib, "offset": "0s"}
                assert child.find("adjust-volume") is None
                assert ET.tostring(child.find("timeMap")) == ET.tostring(prior.find("timeMap"))
                (curve,) = volume.findall("./param[@name='amount']/keyframeAnimation")
                assert [
                    (Fraction(k.attrib["time"].removesuffix("s")) * 30, k.attrib["value"][-2:])
                    for k in curve
                ] == (
                    [(0, "dB"), (15, "dB"), (30, "dB")]
                    if index == 0
                    else [(0, "dB"), (7, "dB"), (14, "dB"), (15, "dB")]
                )
                assert [
                    float(k.attrib["value"].removesuffix("dB")) for k in curve
                ] == pytest.approx(((-7, -17, -22.45454545), (-22.45454545, -25, -29, -29))[index])
                assert all(k.attrib["interp"] == k.attrib["curve"] == "linear" for k in curve)


@pytest.mark.parametrize(
    "look, color, bold",
    [
        ("standard", "#23a5e1", False),
        ("large", "#23a5e1", True),
        ("boxed", None, False),
    ],
)
def test_workbench_matched_render_handoff_carries_itt_style(tmp_path, look, color, bold):
    runs, _ = seed(tmp_path)
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        plan = done(base, "manual-plans", projectId=PROJECT, clips=runs[:1], game="project")[
            "jobId"
        ]
        editor = http_json(base, f"/api/creation/jobs/{plan}/edit?planId=manual")
        (source,) = editor["clips"]
        revision = done(
            base,
            "revisions",
            parentJobId=plan,
            planId="manual",
            clips=[
                {
                    **{key: source[key] for key in ("clipId", "startUs", "endUs")},
                    "speed": {"numerator": 1, "denominator": 1},
                    "transitionIn": {"type": "cut", "frames": 0},
                }
            ],
            expectedParentReceiptSha256=editor["expectedParentReceiptSha256"],
            revisionGuard="new",
            subtitleOverrides=[{"clipId": source["clipId"], "text": "Test subtitle"}],
        )["jobId"]
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(accept_downloads=True)
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={revision}")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            page.get_by_role("tab", name="导出", exact=True).click()
            with page.expect_download() as event:
                page.get_by_role("button", name="下载 FCPXML", exact=True).click()
            direct = ET.parse(event.value.path()).find(".//caption")
            assert direct.find("./text-style-def/text-style").attrib == {}
            assert direct.findtext("./text/text-style") == "Test subtitle"

            page.locator(".subtitle-choice").select_option("burn")
            page.get_by_label("字幕样式").select_option(look)
            if color is not None:
                page.get_by_label("字幕颜色").fill(color)
            page.locator(".export-movie").click()
            pw.expect(page.get_by_role("link", name="下载 MP4")).to_be_visible(timeout=45000)
            with page.expect_download(timeout=30000) as event:
                page.get_by_role("button", name="下载成片混音交接包", exact=True).click()
            with ZipFile(event.value.path()) as bundle:
                assert bundle.testzip() is None
                manifest = json.loads(bundle.read("manifest.json"))
                ass = bundle.read("captions.ass")
                assert manifest["styledSubtitles"]["sha256"] == hashlib.sha256(ass).hexdigest()
                ass_style = next(line for line in ass.splitlines() if line.startswith(b"Style: "))
                fields = ass_style.split(b",")
                assert fields[3] == (b"&H00E1A523" if color is not None else b"&H00FFFFFF")
                assert fields[7] == (b"1" if bold else b"0")
                expected = {"fontColor": "0.137255 0.647059 0.882353 1"} if color else {}
                if bold:
                    expected["bold"] = "1"
                assert "Test subtitle" in bundle.read("subtitles.srt").decode()
                for filename in ("timeline.fcpxml", "timeline-mix.fcpxml"):
                    caption = ET.fromstring(bundle.read(filename)).find(".//caption")
                    style = caption.find("./text-style-def/text-style")
                    assert style.attrib == expected
                    style.attrib.clear()
                    # Ignore indentation of the following sibling; the iTT cue is unchanged.
                    caption.tail = direct.tail = None
                    assert ET.tostring(caption) == ET.tostring(direct)
        finally:
            browser.close()
