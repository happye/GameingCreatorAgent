"""Opt-in Linux integration: no recorded footage, no remote models, no downloads.

Run from a prepared checkout with its existing FFmpeg, CJK fonts, optional pinned
internal Piper pilot and NumPy, using the project interpreter (Python 3.13):

    GCA_RUN_NATIVE_90=1 PYTHONPATH=src python -m pytest -q -s tests/acceptance_native90.py

The filename keeps this out of automatic pytest discovery. The temporary project
gets real local media and real image evidence, but its observation text is planted.
This is not a vision-quality, musical, licensing or Windows acceptance test.
"""

import asyncio
import base64
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler
from uuid import uuid4

import pytest
from f_mixed_sources import FFMPEG, FFPROBE, http_json, run_ffmpeg, start_http, stop_http, wait_job
from test_sqlite_store import CONFIG, HASH

from gamingcreator.application.media import SamplingParameters
from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.creation_subtitles import parse_srt
from gamingcreator.domain.models import SemanticEvent
from gamingcreator.domain.time import SourceRange
from gamingcreator.infrastructure import piper_local
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

CHECKOUT = Path(__file__).resolve().parents[1]
P = "artifacts/project"
SCRIPT = """这是一段九十秒的合成测试。
三组画面来自三条独立的录像。
第一段以红色作为底色。
请看画面右侧的白色方块。
它会按照固定节奏出现和消失。
画面底部是根据旁白生成的字幕。
背景声和人声会同时播放。
每一段录像都保留原来的顺序。
注意不要让字卡遮住画面下方。
这里也会检查声音是否清晰。
现在检查不同素材之间的衔接。
接下来请留意第一次颜色切换。
第二段使用绿色作为底色。
这里保留了另一种频率的原声。
请注意字幕能否跟上每句话。
音量的变化由项目内部处理。
每段录制都拥有独立的时间轴。
输出时则采用统一的画面速度。
左上角是第二组画面的标记。
白色方块仍在保持相同节奏。
它的边缘不应出现突然的跳动。
接下来请留意下一次颜色变化。
还有一组蓝色画面需要核对。
这组素材本身没有录制声音。
如果配音继续播放，说明音轨没有中断。
左上角的标题也应当先出现再离开。
这里可以检查静音素材的处理。
读完每句话，字幕就会自动切换。
所有画面都来自本机生成的色块。
没有使用真实的游戏录屏。
画面结束以前，背景测试音仍会保留。
以上内容只用于离线软件测试。"""


async def prepare(root):
    inputs = root / "fixtures"
    inputs.mkdir(exist_ok=True)
    project = root / "artifacts/project"
    proc = FfmpegMediaProcessor(root)
    store = await SqliteTimelineStore.open(project)
    try:
        for i, (color, rate, tone, name) in enumerate(
            [("red", 24, 440, "红色"), ("green", 30, 880, "绿色"), ("blue", 60, 0, "蓝色")]
        ):
            run_id = f"run-{i}"
            path = inputs / f"{name}_{rate}.mp4"
            if not path.exists():
                cmd = ["-f", "lavfi", "-i", f"color=c={color}:s=320x180:r={rate}:d=30"]
                if tone:
                    cmd += [
                        "-f",
                        "lavfi",
                        "-i",
                        f"sine=frequency={tone}:sample_rate=48000:duration=30",
                        "-c:a",
                        "aac",
                    ]
                cmd += [
                    "-vf",
                    "drawbox=x=300:y=70:w=10:h=40:c=white:t=fill:enable='lt(mod(t,3),1.5)'",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(path),
                ]
                run_ffmpeg(cmd)
            d = project / "runs" / run_id / "media"
            bundle = await proc.preprocess(
                path,
                d,
                SamplingParameters(interval_seconds=Fraction(1), max_width=160, max_frames=32),
                CancellationContext(run_id, 120),
            )
            assert bundle.asset.duration_us == 30_000_000, bundle.asset
            events = []
            for j in range(10):
                start = 3_000_000 * j
                image = next(
                    row
                    for row in bundle.images
                    if start <= row.source_time.time_us < start + 3_000_000
                )
                events.append(
                    SemanticEvent(
                        f"e{i}-{j}",
                        bundle.asset.media_id,
                        run_id,
                        SourceRange(start, start + 3_000_000, bundle.asset.duration_us),
                        (f"{name}底图右侧白色矩形，第{j + 1}段",),
                        ("测试",),
                        (image.evidence_id,),
                        "visual",
                        None,
                    )
                )
            await store.create_run(run_id, bundle.asset, CONFIG)
            await store.begin_stage(run_id, "media", HASH)
            await store.persist_media_bundle(run_id, bundle)
            await store.begin_stage(run_id, "vision", HASH)
            await store.persist_timeline(run_id, "vision", tuple(events), (), HASH)
            await store.complete_run(run_id)
    finally:
        await store.close()
    bgm = inputs / "sine.wav"
    if not bgm.exists():
        run_ffmpeg(
            ["-f", "lavfi", "-i", "sine=frequency=2000:sample_rate=48000:duration=90", str(bgm)]
        )


def produce(root, base):
    def api(path, body=None):
        return http_json(base, "/api/creation/" + path, body, timeout=90)

    def job(kind, **values):
        req = dict(requestId=uuid4().hex, **values)
        r = api(kind, req)
        end = wait_job(base, r["jobId"], timeout=300)
        if end["status"] != "completed":
            raise AssertionError(str(end)[:1700])
        return end

    x = api("voices")
    voice = next(
        a for a in x["voices"] if a["voiceId"] == "piper:zh_CN-huayan-medium" and not a["paid"]
    )
    plan = job(
        "plans",
        projectId=P,
        runIds=["run-0", "run-1", "run-2"],
        fps=30,
        brief=dict(
            game="色块测试",
            contentType="commentary",
            platforms=["bilibili"],
            targetDuration=90,
            objective="离线解说测试",
            audience="开发者",
            tone="清楚",
            mandatoryTopics=["红色", "绿色", "蓝色"],
            exclude=[],
        ),
    )
    choice = next(p for p in plan["plans"] if p["id"] == "commentary-evidence")
    assert sum(row["outputFrames"] for row in choice["segments"]) == 2700
    assert [s["runId"] for s in choice["segments"]] == [
        f"run-{i}" for i in range(3) for _ in range(10)
    ]
    editor = api("jobs/" + plan["jobId"] + "/edit?planId=" + choice["id"])
    narr = job("narrations", text=SCRIPT, voiceId=voice["voiceId"], projectId=P)
    asset = narr["narrationAsset"]
    assert asset["text"] == SCRIPT and asset["voice"]["voiceId"] == voice["voiceId"]
    timing = api(
        "jobs/"
        + narr["jobId"]
        + "/narration-timing?"
        + urlencode({"project": P, "receipt": asset["receiptSha256"]})
    )
    assert asset["sampleRate"] == 22050
    assert 75 * asset["sampleRate"] < asset["sampleCount"] < 89 * asset["sampleRate"]
    params = layer_settings(root, api, editor, narr, asset)
    rev = job("revisions", **params)
    opened = api("jobs/" + rev["jobId"] + "/edit?planId=" + choice["id"])
    assert opened == rev["editor"]
    rendered = job(
        "renders",
        revisionJobId=rev["jobId"],
        width=640,
        height=360,
        expectedParentReceiptSha256=opened["expectedParentReceiptSha256"],
        subtitleMode="burn",
        subtitleStyle="boxed",
    )

    return rendered, narr, timing


def layer_settings(root, api, editor, narr, asset):
    track = api(
        "music",
        dict(
            fileName="sine.wav",
            dataBase64=base64.b64encode((root / "fixtures/sine.wav").read_bytes()).decode(),
            title="合成检验音",
            licenseStatus="unknown",
        ),
    )
    overlays = []
    for i, (start, text, preset) in enumerate(
        [
            (0, "三色录像回归测试", "opening"),
            (90, "红色样本", "game-slide"),
            (900, "绿色样本", "game-slide"),
            (1800, "蓝色样本", "game-slide"),
        ]
    ):
        card = api("overlay-assets", dict(kind="text", text=text, preset=preset))
        overlays.append(
            dict(
                overlayId=str(i + 1) * 32,
                kind="text",
                text=text,
                assetId=card["assetId"],
                assetReceiptSha256=card["assetReceiptSha256"],
                x=300 if i else 2250,
                y=600 if i else 2800,
                width=3000 if i else 5500,
                startFrame=start,
                endFrame=start + 75,
                fadeInFrames=0 if i else 6,
                fadeOutFrames=6,
            )
        )
    params = {k: editor[k] for k in ["parentJobId", "planId", "expectedParentReceiptSha256"]}
    params.update(
        clips=[
            {k: row[k] for k in ["clipId", "startUs", "outputFrames"]} for row in editor["clips"]
        ],
        overlays=dict(schemaVersion="creation-overlays-v1", items=overlays),
        audioMix=dict(
            sourceGainDb=-15,
            ducking="source-v1",
            bgm=dict(
                trackId=track["trackId"], trackReceiptSha256=track["trackReceiptSha256"], gainDb=-15
            ),
        ),
        narration=dict(
            assetJobId=narr["jobId"],
            receiptSha256=asset["receiptSha256"],
            startFrame=30,
            gainDb=0,
            ducking="narration-v1",
        ),
    )
    return params


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cmd(name, *args):
    return subprocess.check_output([name, "-v", "error", *map(str, args)], timeout=60)


def ff(*args):
    return cmd(FFMPEG, "-nostdin", *args)


def probe(source):
    return json.loads(
        cmd(FFPROBE, "-count_frames", "-show_streams", "-show_format", "-of", "json", source)
    )


def verify_receipt(video, wav, rendered, clock):
    out = video.parent
    srt = out / "subtitles.srt"
    receipt = json.loads((out / "receipt.json").read_text())
    for p in ("narration.txt", "subtitles.srt", "captions.ass", "video.mp4"):
        assert digest(out / p) == receipt["files"][p]
    assert digest(out / "receipt.json") == rendered["artifact"]["receiptSha256"]
    assert digest(wav) == receipt["narration"]["wavSha256"]
    assert receipt["narration"]["voice"]["engine"] == "piper-local-v1"
    assert (
        receipt["narration"]["startSample"] == 48000
        and receipt["presentation"]["subtitleStyle"] == "boxed"
    )
    assert len(receipt["overlays"]["items"]) == 4
    assert (
        "timed text/image overlays" in receipt["limitations"]
        and "no overlays" not in receipt["limitations"]
    )
    meta = probe(video)
    v, a = meta["streams"]
    assert (v["codec_name"], v["nb_read_frames"], v["avg_frame_rate"], v["width"], v["height"]) == (
        "h264",
        "2700",
        "30/1",
        640,
        360,
    )
    assert (a["codec_name"], a["profile"], a["sample_rate"], a["channels"], a["duration_ts"]) == (
        "aac",
        "LC",
        "48000",
        2,
        4320000,
    )
    assert Fraction(meta["format"]["duration"]) == 90 and all(
        Fraction(s["start_time"]) == 0 and Fraction(s["duration"]) == 90 for s in (v, a)
    )
    spans = clock["spans"]
    assert (
        len(spans)
        == 32
        == int(probe(srt)["streams"][0]["nb_read_frames"])
        == receipt["subtitles"]["cueCount"]
    )
    assert (
        clock["sampleRate"] == 22050 and clock["sampleCount"] == receipt["narration"]["sampleCount"]
    )
    assert spans[0]["startSample"] == 0 and spans[-1]["endSample"] == clock["sampleCount"]
    assert all(a["endSample"] == b["startSample"] for a, b in zip(spans, spans[1:], strict=False))
    assert receipt["subtitles"]["mode"] == "burn"
    cues = parse_srt(srt.read_text())
    assert len(cues) == len(spans)
    assert SCRIPT == "".join(s["text"] for s in spans) == (out / "narration.txt").read_text()
    for cue, span in zip(cues, spans, strict=True):
        assert cue.text == span["text"].strip()
        assert cue.start == 1 + Fraction(
            span["startSample"] * 1000 // 22050, 1000
        ) and cue.end == 1 + Fraction(span["endSample"] * 1000 // 22050, 1000)
    return receipt, a, cues


def verify_audio(video, wav, cues, np):
    def samples(source):
        return np.frombuffer(
            ff("-i", source, "-vn", "-ar", "48000", "-ac", "1", "-f", "f32le", "-"), dtype="<f4"
        )

    mix = samples(video)
    voice = samples(wav)
    corrs = []
    for cue in cues:
        left = int(cue.start * 48000)
        right = int(cue.end * 48000)
        corrs.append(float(np.corrcoef(voice[left - 48000 : right - 48000], mix[left:right])[0, 1]))
    # A speech harmonic can look like the test tone in a short window. Estimate the
    # mono reference gain, remove it from a measurement copy and probe 27 s per source.
    ref = mix[48000 : 48000 + len(voice)]
    assert ref.size == voice.size and np.isfinite(corrs).all()
    residual = mix.copy()
    residual[48000 : 48000 + len(voice)] -= voice * ((voice @ ref) / (voice @ voice))
    tones = []
    for start in (1, 31, 61):
        chunk = residual[start * 48000 : (start + 27) * 48000]
        spectrum = 2 * np.abs(np.fft.rfft(chunk)) / len(chunk)
        tones.append([round(float(spectrum[27 * hz]), 7) for hz in (440, 880, 2000)])
    tail = mix[89 * 48000 : 90 * 48000]
    tail_music = float(2 * abs(np.fft.rfft(tail)[2000]) / len(tail))
    assert len(tail) == 48000 and tail_music > 0.005
    for index, (red, green, music) in enumerate(tones):
        assert music > 0.0002
        assert red > 0.001 if index == 0 else red < 0.0005
        assert green > 0.001 if index == 1 else green < 0.0005
    assert min(corrs) > 0.90
    return corrs, tones, tail_music


def verify_frames(video, cues, np):
    # Decode all frames. Ensure every frame has its source colour, all 3 moving labels have
    # increasing right edges and clear afterwards, and there is subtitle ink at each cue.
    source_counts = np.zeros((3, 3), dtype=int)
    ink = []
    extent = {}
    header = {}
    with subprocess.Popen(
        [
            FFMPEG,
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(video),
            "-an",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        stdout=subprocess.PIPE,
    ) as child:
        for n in range(2700):
            b = child.stdout.read(640 * 360 * 3)
            assert len(b) == 640 * 360 * 3, n
            frame = np.frombuffer(b, dtype=np.uint8).reshape(360, 640, 3)
            color = frame[204, 42]
            source_counts[n // 900, color.argmax()] += 1
            ink.append(int((frame[265:358, 30:610, :].min(axis=2) > 170).sum()))
            if n in [0, 10, 35, 80]:
                header[n] = int((frame[98:181, 135:508].min(axis=2) > 170).sum())
            for start in (90, 900, 1800):
                if 0 <= n - start <= 10 or n - start in (78,):
                    # The upper navy edge of the card has low maximum RGB, unlike all source plates.
                    plane = frame[31, 0:235, :]
                    extent[n] = int(np.flatnonzero(plane.max(axis=1) < 93).max(initial=-1) + 1)
        assert not child.stdout.read(1)
        assert child.wait() == 0
    cue_ink = [ink[int(15 * (c.start + c.end))] for c in cues]
    assert np.array_equal(source_counts, np.eye(3, dtype=int) * 900)
    assert min(cue_ink) > 20 and not any(ink[:29]) and not any(ink[int(cues[-1].end * 30) + 2 :])
    assert header[0] == header[80] == 0 and header[35] > 100
    for n in [90, 900, 1800]:
        assert extent[n] == extent[n + 78] == 0
        assert 0 < extent[n + 1] < extent[n + 3] < extent[n + 6] < extent[n + 9]
    return source_counts, cue_ink, header, extent


def verify(video, wav, rendered, clock, np):
    receipt, a, cues = verify_receipt(video, wav, rendered, clock)
    corrs, tones, tail_music = verify_audio(video, wav, cues, np)
    source_counts, cue_ink, header, extent = verify_frames(video, cues, np)
    result = dict(
        video=digest(video),
        fps=30,
        frames=2700,
        sourceFrameCounts=source_counts.tolist(),
        audioSamples=a["duration_ts"],
        sampleRate=int(a["sample_rate"]),
        speechSamples=clock["sampleCount"],
        speechRate=clock["sampleRate"],
        narrationSeconds=clock["sampleCount"] / clock["sampleRate"],
        SRTs=len(cues),
        first=float(cues[0].start),
        last=float(cues[-1].end),
        cueInkMin=min(cue_ink),
        cueAudioCorrMin=min(corrs),
        toneAmplitudes440_880_2000=tones,
        tailMusicAmplitude=tail_music,
        header=header,
        slideRightExclusive=extent,
        limitations=receipt["limitations"],
    )
    print(json.dumps(result, ensure_ascii=False))


def restrict_http(monkeypatch, port):
    """Fail on non-Studio Python client connections, even if a client retries.

    This guard is not an OS firewall. FFmpeg and local voice workers are
    subprocesses; all their inputs must still be local project fixtures.
    """
    blocked = []
    resolve = socket.getaddrinfo
    connect = socket.socket.connect
    connect_ex = socket.socket.connect_ex

    def reject(*args, **kwargs):
        blocked.append(True)
        raise AssertionError("Only the local Studio HTTP port is allowed")

    def require_local(address):
        if address != ("127.0.0.1", port):
            reject()

    def local_resolve(host, service, *args, **kwargs):
        require_local((host, service))
        return resolve(host, service, *args, **kwargs)

    def local_connect(sock, address):
        require_local(address)
        return connect(sock, address)

    def local_connect_ex(sock, address):
        require_local(address)
        return connect_ex(sock, address)

    monkeypatch.setattr(socket, "getaddrinfo", local_resolve)
    monkeypatch.setattr(socket.socket, "connect", local_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", local_connect_ex)
    monkeypatch.setattr(socket.socket, "sendto", reject)
    monkeypatch.setattr(HTTPRedirectHandler, "redirect_request", reject)
    return blocked


@pytest.mark.media
@pytest.mark.skipif(
    sys.platform != "linux" or os.environ.get("GCA_RUN_NATIVE_90") != "1",
    reason="Only run explicitly on Linux with a pre-provisioned internal voice",
)
def test_local_studio_native_90(tmp_path, monkeypatch):
    np = pytest.importorskip("numpy")
    if not (FFMPEG.is_file() and FFPROBE.is_file() and piper_local.configured(CHECKOUT)):
        pytest.skip("Offline FFmpeg and the internal Piper pilot must already be present.")
    if shutil.disk_usage(tmp_path).free < 600 * 1024 * 1024:
        pytest.skip("Less than 600 MiB free for the isolated integration test.")
    for key in ("DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    tools = tmp_path / ".tools/ffmpeg/bin"
    tools.mkdir(parents=True)
    for item in (FFMPEG, FFPROBE):
        shutil.copy2(item, tools / item.name)
    interpreter = ".tools/piper/venv/bin/python"
    dest = tmp_path / interpreter
    dest.parent.mkdir(parents=True)
    shutil.copy2(CHECKOUT / interpreter, dest)
    packages = ".tools/piper/venv/lib/python3.13/site-packages"
    shutil.copytree(
        CHECKOUT / packages,
        tmp_path / packages,
        symlinks=True,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    folder = Path(".cache/models/piper") / piper_local.NAME
    (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    for filename in piper_local.FILES:
        shutil.copy2(
            CHECKOUT / folder / filename, tmp_path / folder / filename, follow_symlinks=False
        )
    assert piper_local.configured(tmp_path)
    asyncio.run(prepare(tmp_path))
    server, thread, base = start_http(tmp_path)
    try:
        denied = restrict_http(monkeypatch, server.server_port)
        rendered, narr, timing = produce(tmp_path, base)
        jobs = server.creation_jobs
        video = jobs.directory(rendered["jobId"]) / "result/video.mp4"
        wav = jobs.directory(narr["jobId"]) / "result/narration.wav"
    finally:
        stop_http(server, thread)
    assert not denied
    assert not (tmp_path / "artifacts/billing").exists()
    verify(video, wav, rendered, timing, np)
