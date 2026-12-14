"""Native narration placement, gain, ducking, fit checks and fail-closed identity."""

# ruff: noqa: F811
import array
import asyncio
import hashlib
import json
import math
import wave

import pytest
from test_creation_audio_render import TOOLS, amplitude, inputs, pcm, tool

from gamingcreator.application.narration import NarrationRequest
from gamingcreator.application.providers import CancellationContext
from gamingcreator.application.rendering import RenderClip, RenderPlan
from gamingcreator.domain.creation_audio import AudioMix, BgmSelection
from gamingcreator.domain.creation_narration import NarrationSelection
from gamingcreator.domain.time import SourceRange
from gamingcreator.infrastructure import sapi_narration as sapi
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.ffmpeg_render import FfmpegCreationRenderer, _mix_filter
from gamingcreator.infrastructure.narration_mix import narration_filter

TEXT = "旁白 <speak> & 测试"


def build(tmp_path, monkeypatch, name="narr", seconds=0.5, hz=660, job="c" * 32):
    """A tiny sine narration made through the real artifact writer with a fake COM engine."""

    async def invoke(mode, request_path, context):
        if mode == "list":
            return json.dumps(
                [{"voiceId": "v", "description": "fixture", "language": "804"}]
            ).encode()
        request = json.loads(request_path.read_text(encoding="utf-8"))
        count = round(seconds * 22050)
        with wave.open(request["wavPath"], "wb") as wav:
            wav.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
            wav.writeframes(
                b"".join(
                    round(16000 * math.sin(2 * math.pi * hz * i / 22050)).to_bytes(
                        2, "little", signed=True
                    )
                    for i in range(count)
                )
            )
        return b"{}"

    monkeypatch.setattr(sapi, "_invoke", invoke)
    return asyncio.run(
        sapi.synthesize_local_narration(
            NarrationRequest("req", "project", TEXT, "v"),
            tmp_path / name,
            CancellationContext(job, 30),
        )
    )


def select(artifact, start=0, gain=0, duck="off", job="c" * 32):
    return NarrationSelection(job, artifact.receipt_sha256, start, float(gain), duck)


async def render(source, output, artifact, selection, track=None, mix=None, **kwargs):
    context = CancellationContext("narration-native", 90)
    asset = await FfmpegMediaProcessor(TOOLS).probe(source, context)
    plan = RenderPlan((RenderClip(asset, SourceRange(0, 4_000_000, asset.duration_us), 40),), 10)
    return await FfmpegCreationRenderer(TOOLS).render(
        plan,
        output,
        (source,),
        context,
        64,
        48,
        audio_mix=mix,
        music=track,
        narration=selection,
        narration_artifact=artifact,
        **kwargs,
    )


def span(samples, hz, window=0.01, floor=0.1):
    hits = [
        i
        for i in range(len(samples) // 480)
        if amplitude(samples, hz, i * window, (i + 1) * window) > floor
    ]
    return hits[0] * window, (hits[-1] + 1) * window


def db(a, b):
    return 20 * math.log10(a / b)


@pytest.mark.parametrize("duck", ["off", "narration-v1"])
def test_only_ducking_uses_a_second_voice_branch(duck):
    selection = NarrationSelection("a" * 32, "b" * 64, 75, -3.0, duck)
    graph = narration_filter(selection, frames=900, fps=30, index=8)
    assert "adelay=120000S:all=1,apad,atrim=end_sample=1440000," in graph
    assert "volume=-3.0dB[nvoice]" in graph
    assert "anullsink" not in graph
    if duck == "off":
        assert "asplit" not in graph and "[nkey]" not in graph
        assert "[bed][nvoice]amix=" in graph
    else:
        assert "asplit=2[nraw][nkey]" in graph
        assert "[voicea][voiceb]amerge=inputs=2,asplit=2[voiceleft][voiceright]" in graph
        assert "[voicebed][nkey]sidechaincompress=" in graph
        assert "[nducked][nvoice]amix=" in graph


@pytest.mark.parametrize(
    ("fps", "frames", "start", "bed_packet", "voice_packet", "rate"),
    [
        (30, 75, 0, 1024, 2048, 22050),
        (24, 73, 4, 353, 1777, 44100),
        (60, 151, 20, 8192, 511, 48000),
    ],
)
def test_ducking_pairs_stereo_samples_and_keeps_both_tails(
    fps, frames, start, bed_packet, voice_packet, rate
):
    # Four distinct tones detect swaps, downmix, dropped bed or a padded voice tail.
    # The first case has the clocks of a 39+36-frame script-first edit.
    total = round(frames * 48000 / fps)
    selection = NarrationSelection("a" * 32, "b" * 64, start, -6.0, "narration-v1")
    graph = narration_filter(selection, frames, fps, 1)
    bed = (
        "aevalsrc=0.12*sin(2*PI*440*t)|0.12*sin(2*PI*550*t)"
        f":s=48000:n={bed_packet}:c=stereo:d={frames / fps:.12f}"
    )
    voice = (
        "aevalsrc=0.3*sin(2*PI*660*t)|0.3*sin(2*PI*770*t)"
        f":s={rate}:n={voice_packet}:c=stereo:d={(frames - start) / fps:.12f}"
    )
    raw = tool(
        "-f",
        "lavfi",
        "-i",
        bed,
        "-f",
        "lavfi",
        "-i",
        voice,
        "-filter_complex",
        "[0:a:0]volume=0.0dB[bed];" + graph,
        "-map",
        "[mixed]",
        "-f",
        "f32le",
        "-",
    )
    samples = array.array("f", raw)
    assert len(samples) == 2 * total
    for channel, bed_hz, voice_hz in ((0, 440, 660), (1, 550, 770)):
        signal = samples[channel::2]
        if start:
            assert amplitude(signal, voice_hz, 0, 0.1) < 0.001
            assert amplitude(signal, bed_hz, 0, 0.1) == pytest.approx(0.12, abs=0.001)
        # Windows through the final half-second, including the very last 100ms.
        for i in range(1, 6):
            end = total / 48000 - (i - 1) / 10
            assert amplitude(signal, voice_hz, end - 0.1, end) == pytest.approx(0.15, abs=0.003)
            assert 0.002 < amplitude(signal, bed_hz, end - 0.1, end) < 0.03
            assert amplitude(signal, 1430 - voice_hz, end - 0.1, end) < 0.001
            assert amplitude(signal, 990 - bed_hz, end - 0.1, end) < 0.001


@pytest.mark.parametrize("voice_duck", ["off", "narration-v1"])
def test_music_and_voice_ducking_preserve_each_tone_until_the_last_frame(voice_duck):
    mix = AudioMix(BgmSelection("a" * 32, "b" * 64, 0), 0, "source-v1")
    graph = _mix_filter(mix, 75, 30, "bed")
    assert "[musica][musicb]amerge=inputs=2" in graph
    selection = NarrationSelection("c" * 32, "d" * 64, 0, 0.0, voice_duck)
    graph += ";" + narration_filter(selection, 75, 30, 2)
    args = []
    for hz, rate, packet in ((440, 48000, 1024), (880, 44100, 517), (660, 22050, 2048)):
        args.extend(["-f", "lavfi", "-i", f"sine=f={hz}:r={rate}:d=2.5:samples_per_frame={packet}"])
    raw = tool(*args, "-filter_complex", graph, "-map", "[mixed]", "-ac", "1", "-f", "f32le", "-")
    samples = array.array("f", raw)
    assert len(samples) == 120000
    # A complete AAC or PCM duration is insufficient: source and voice alone
    # can conceal a missing music tail. Compare each tone with its steady level.
    for hz in (440, 880, 660):
        level = amplitude(samples, hz, 1.4, 1.5)
        assert level > 0.001
        for index in range(19, 25):
            assert amplitude(samples, hz, index / 10, (index + 1) / 10) == pytest.approx(
                level, rel=0.05
            )


def test_delayed_voice_reaches_the_last_sample_without_an_idle_split():
    selection = NarrationSelection("a" * 32, "b" * 64, 75, 0.0, "off")
    graph = narration_filter(selection, frames=180, fps=30, index=1)
    raw = tool(
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=48000:cl=stereo:d=6",
        "-f",
        "lavfi",
        "-i",
        "sine=f=660:r=22050:d=3.5",
        "-filter_complex",
        "[0:a:0]volume=0.0dB[src];[src]anull[bed];" + graph,
        "-map",
        "[mixed]",
        "-f",
        "s16le",
        "-",
    )
    assert len(raw) == 6 * 48_000 * 2 * 2
    assert not any(raw[: 2 * 48_000 * 4])
    assert any(raw[-4_800 * 4 :])


@pytest.mark.parametrize("start", [0, 12])
def test_start_frame_places_tone_without_changing_video_clock(tmp_path, monkeypatch, start):
    source, _ = inputs(tmp_path, sound=False)
    artifact = build(tmp_path, monkeypatch)
    before = (source.read_bytes(), artifact.wav_path.read_bytes())
    result = asyncio.run(render(source, tmp_path / "out", artifact, select(artifact, start)))
    samples = pcm(tmp_path / "out/video.mp4")
    assert result["frames"] == 40 and result["videoDuration"] == "4"
    assert abs(len(samples) - 4 * 48000) <= 1024
    begin, end = span(samples, 660)
    assert abs(begin - start / 10) <= 0.03 and abs(end - (start / 10 + 0.5)) <= 0.03
    assert amplitude(samples, 660, begin + 0.05, end - 0.05) == pytest.approx(0.49, abs=0.06)
    assert result["narration"]["startSample"] == start * 4800
    assert before == (source.read_bytes(), artifact.wav_path.read_bytes())


def test_narration_that_exactly_fits_the_end_is_accepted(tmp_path, monkeypatch):
    source, _ = inputs(tmp_path, sound=False)
    artifact = build(tmp_path, monkeypatch)
    asyncio.run(render(source, tmp_path / "out", artifact, select(artifact, 35)))
    samples = pcm(tmp_path / "out/video.mp4")
    begin, end = span(samples, 660)
    assert abs(begin - 3.5) <= 0.03 and abs(end - 4) <= 0.03
    assert abs(len(samples) - 4 * 48000) <= 1024


def test_gain_changes_narration_amplitude_per_db(tmp_path, monkeypatch):
    source, _ = inputs(tmp_path)
    artifact = build(tmp_path, monkeypatch)
    levels = {}
    for gain in (0, -6, -20):
        asyncio.run(render(source, tmp_path / f"g{-gain}", artifact, select(artifact, 20, gain)))
        levels[gain] = amplitude(pcm(tmp_path / f"g{-gain}/video.mp4"), 660, 2.1, 2.4)
    assert db(levels[-6], levels[0]) == pytest.approx(-6, abs=0.5)
    assert db(levels[-20], levels[0]) == pytest.approx(-20, abs=1)


def test_ducking_lowers_source_only_while_narration_plays(tmp_path, monkeypatch):
    source, _ = inputs(tmp_path)
    artifact = build(tmp_path, monkeypatch)
    for name, duck in (("off", "off"), ("on", "narration-v1")):
        asyncio.run(render(source, tmp_path / name, artifact, select(artifact, 5, 0, duck)))
    off, on = pcm(tmp_path / "off/video.mp4"), pcm(tmp_path / "on/video.mp4")
    # Source sine plays until 1.5 s; narration covers 0.5..1.0 s.
    assert db(amplitude(on, 440, 0.7, 0.95), amplitude(off, 440, 0.7, 0.95)) <= -10
    assert db(amplitude(on, 440, 1.25, 1.45), amplitude(off, 440, 1.25, 1.45)) == pytest.approx(
        0, abs=2
    )
    assert db(amplitude(on, 440, 0.1, 0.4), amplitude(off, 440, 0.1, 0.4)) == pytest.approx(
        0, abs=1
    )
    assert db(amplitude(on, 660, 0.6, 0.95), amplitude(off, 660, 0.6, 0.95)) == pytest.approx(
        0, abs=1
    )


def test_source_bgm_and_narration_mix_together(tmp_path, monkeypatch):
    source, track = inputs(tmp_path, music_duration=0.25)
    artifact = build(tmp_path, monkeypatch)
    mix = AudioMix(BgmSelection(track.track_id, track.receipt_sha256, 0))
    for name, duck in (("off", "off"), ("on", "narration-v1")):
        asyncio.run(
            render(source, tmp_path / name, artifact, select(artifact, 5, 0, duck), track, mix)
        )
    off, on = pcm(tmp_path / "off/video.mp4"), pcm(tmp_path / "on/video.mp4")
    assert abs(len(off) - 4 * 48000) <= 1024
    for samples in (off, on):
        assert amplitude(samples, 660, 0.6, 0.95) > 0.2
        assert amplitude(samples, 880, 2.1, 2.8) > 0.04  # BGM after narration and source
    assert amplitude(off, 440, 0.2, 0.4) > 0.04 and amplitude(off, 880, 0.2, 0.4) > 0.04
    assert db(amplitude(on, 440, 0.7, 0.95), amplitude(off, 440, 0.7, 0.95)) <= -10
    assert db(amplitude(on, 880, 0.7, 0.95), amplitude(off, 880, 0.7, 0.95)) <= -10
    assert db(amplitude(on, 880, 3.1, 3.8), amplitude(off, 880, 3.1, 3.8)) == pytest.approx(
        0, abs=1
    )


def test_silent_source_without_bgm_renders_narration(tmp_path, monkeypatch):
    source, _ = inputs(tmp_path, sound=False)
    artifact = build(tmp_path, monkeypatch)
    asyncio.run(
        render(source, tmp_path / "out", artifact, select(artifact, 10, -3, "narration-v1"))
    )
    samples = pcm(tmp_path / "out/video.mp4")
    assert amplitude(samples, 660, 1.1, 1.4) > 0.2
    assert amplitude(samples, 440, 0.2, 0.8) < 0.001


@pytest.mark.parametrize("start", [38, 40, 400])
def test_overlong_narration_is_rejected_before_any_output(tmp_path, monkeypatch, start):
    source, _ = inputs(tmp_path, sound=False)
    artifact = build(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="Narration lasts|nonnegative|available"):
        asyncio.run(render(source, tmp_path / "out", artifact, select(artifact, start)))
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("when", ["before", "during"])
@pytest.mark.parametrize("target", ["narration.wav", "narration.txt"])
def test_tampered_asset_is_rejected(tmp_path, monkeypatch, when, target):
    from gamingcreator.infrastructure import ffmpeg_render

    source, _ = inputs(tmp_path, sound=False)
    artifact = build(tmp_path, monkeypatch)
    selection = select(artifact, 0)
    path = artifact.directory / target
    original = ffmpeg_render.run_media_process

    def tamper():
        data = bytearray(path.read_bytes())
        data[-1] ^= 1
        path.write_bytes(data)

    if when == "before":
        tamper()
    else:

        async def changed(arguments, context, **kwargs):
            result = await original(arguments, context, **kwargs)
            if "-count_frames" in arguments:
                tamper()
            return result

        monkeypatch.setattr(ffmpeg_render, "run_media_process", changed)
    with pytest.raises(ValueError):
        asyncio.run(render(source, tmp_path / "out", artifact, selection))
    assert not (tmp_path / "out/receipt.json").exists()
    assert not (tmp_path / "out/video.mp4").exists()


def test_selection_identity_and_pairing_fail_closed(tmp_path, monkeypatch):
    source, _ = inputs(tmp_path, sound=False)
    artifact = build(tmp_path, monkeypatch)
    wrong_job = select(artifact, job="d" * 32)
    wrong_digest = NarrationSelection("c" * 32, "0" * 64, 0, 0.0, "off")
    for selection in (wrong_job, wrong_digest):
        with pytest.raises(ValueError):
            asyncio.run(render(source, tmp_path / "out", artifact, selection))
    with pytest.raises(ValueError, match="together"):
        asyncio.run(render(source, tmp_path / "out", None, select(artifact)))
    with pytest.raises(ValueError, match="together"):
        asyncio.run(render(source, tmp_path / "out", artifact, None))
    with pytest.raises(ValueError, match="outside all input"):
        asyncio.run(render(source, artifact.directory / "out", artifact, select(artifact)))
    assert not (artifact.directory / "out").exists() and not (tmp_path / "out").exists()


def test_receipt_records_narration_text_hash_and_unknown_license(tmp_path, monkeypatch):
    source, _ = inputs(tmp_path, sound=False)
    artifact = build(tmp_path, monkeypatch)
    selection = select(artifact, 7, -3, "narration-v1")
    result = asyncio.run(render(source, tmp_path / "out", artifact, selection))
    receipt = json.loads((tmp_path / "out/receipt.json").read_text(encoding="utf-8"))
    text = (tmp_path / "out/narration.txt").read_bytes()
    assert text == TEXT.encode() == artifact.text_path.read_bytes()
    assert set(receipt["files"]) == {"video.mp4", "narration.txt"}
    assert receipt["files"]["narration.txt"] == hashlib.sha256(text).hexdigest()
    block = receipt["narration"]
    assert block == result["narration"]
    assert block["selection"] == selection.to_json()
    assert block["licenseStatus"] == "unknown"
    assert block["startSample"] == 7 * 4800 and block["rounding"] == "nearest-ties-to-even-48000"
    assert block["sampleCount"] == artifact.sample_count and block["sampleRate"] == 22050
    assert block["wavSha256"] == artifact.wav_sha256 and block["textSha256"] == artifact.text_sha256
    assert block["assetReceiptSha256"] == artifact.receipt_sha256
    assert block["voice"]["voiceId"] == "v" and block["voice"]["engine"] == "windows-sapi"


def test_render_without_narration_is_unchanged(tmp_path):
    source, _ = inputs(tmp_path)

    async def scenario():
        context = CancellationContext("plain", 90)
        asset = await FfmpegMediaProcessor(TOOLS).probe(source, context)
        plan = RenderPlan(
            (RenderClip(asset, SourceRange(0, 4_000_000, asset.duration_us), 40),), 10
        )
        return await FfmpegCreationRenderer(TOOLS).render(
            plan, tmp_path / "plain", (source,), context, 64, 48
        )

    result = asyncio.run(scenario())
    assert "narration" not in result and set(result["files"]) == {"video.mp4"}
    assert not (tmp_path / "plain/narration.txt").exists()
