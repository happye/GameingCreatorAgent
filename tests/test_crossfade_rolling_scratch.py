"""Real FFmpeg parity and failure boundaries for consumed transition joins."""

import asyncio
import hashlib
import json
import shutil
from fractions import Fraction
from pathlib import Path
from time import perf_counter

import pytest
from test_creation_subtitles import asset
from test_overlay_composition import red_png, tool

from gamingcreator.application.providers import CancellationContext
from gamingcreator.application.rendering import RenderClip, RenderPlan
from gamingcreator.domain.creation_overlays import CreationOverlays
from gamingcreator.domain.creation_subtitles import SubtitleCue
from gamingcreator.domain.time import SourceRange
from gamingcreator.infrastructure import crossfade_render, ffmpeg_render
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.overlay_assets import OverlayAssetLibrary

TOOLS = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = 256, 144


async def fixture_plan(repository):
    bins = repository / ".tools/ffmpeg/bin"
    bins.mkdir(parents=True)
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        shutil.copy(TOOLS / ".tools/ffmpeg/bin" / name, bins / name)
    ffmpeg = bins / "ffmpeg.exe"
    paths = [repository / "a.mkv", repository / "b.mkv"]
    tool(
        ffmpeg,
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=s={WIDTH}x{HEIGHT}:r=25:d=2",
        "-itsoffset",
        "0.2",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:sample_rate=44100:duration=1.8",
        "-c:a",
        "pcm_s16le",
        "-c:v",
        "libx264",
        paths[0],
    )
    tool(
        ffmpeg,
        "-f",
        "lavfi",
        "-i",
        f"smptebars=s={WIDTH}x{HEIGHT}:r=60:d=2",
        "-c:v",
        "libx264",
        paths[1],
    )
    context = CancellationContext("transition-scratch-synthetic", 60)
    processor = FfmpegMediaProcessor(repository)
    sources = [await processor.probe(p, context) for p in paths]
    clips = tuple(
        RenderClip(
            sources[i % 2],
            SourceRange(
                (i // 2) * 10_000, 1_000_000 + (i // 2) * 10_000, sources[i % 2].duration_us
            ),
            length,
            speed,
        )
        for i, (length, speed) in enumerate(
            ((30, Fraction(1)), (60, Fraction(1, 2)), (15, Fraction(2)), (30, Fraction(1))) * 2
        )
    )
    # One uninterrupted chain exercises rolling cleanup inside a transition group.
    plan = RenderPlan(clips, 30, (0, 3, 3, 3, 6, 3, 3, 3))
    image = await OverlayAssetLibrary(repository).register_png(red_png())
    overlays = CreationOverlays.from_json(
        {
            "schemaVersion": "creation-overlays-v1",
            "items": [
                dict(
                    overlayId="a" * 32,
                    kind="image",
                    x=40,
                    y=1000,
                    width=2000,
                    startFrame=25,
                    endFrame=100,
                    fadeInFrames=5,
                    fadeOutFrames=4,
                    assetId=image.asset_id,
                    assetReceiptSha256=image.receipt_sha256,
                ),
            ],
        }
    )
    return ffmpeg, paths, plan, overlays


def run_local_parity(tmp_path, monkeypatch, modes):
    original = crossfade_render.run_media_process

    async def scenario():
        repository = tmp_path / "repository"
        ffmpeg, paths, plan, overlays = await fixture_plan(repository)
        context = CancellationContext("transition-scratch-synthetic", 60)
        renderer = ffmpeg_render.FfmpegCreationRenderer(repository)
        cues = (SubtitleCue(Fraction(2, 5), Fraction(4, 3), "Synthetic caption"),)
        returncode = []

        for mode in modes:
            if mode == "groups":
                plan = RenderPlan(plan.clips, 30, (0, 6, 0, 6, 0, 6, 0, 6))
            target = tmp_path / mode
            samples = []
            commands = []

            async def logged(
                args, context, *, _target=target, _commands=commands, _samples=samples, **kw
            ):
                if "output_limit" in kw:
                    name = kw["output_limit"].path.name
                    # The ASS filter uses escaped forward-slash paths on Windows.
                    _commands.append(
                        tuple(
                            arg.replace(ffmpeg_render.filter_path(_target), "TARGET").replace(
                                str(_target), "TARGET"
                            )
                            for arg in args
                        )
                    )
                    result = await original(args, context, **kw)
                    _samples.append(
                        (
                            name,
                            tuple(sorted(p.name for p in _target.glob("*.nut"))),
                            sum(p.stat().st_size for p in _target.iterdir() if p.is_file()),
                        )
                    )
                    return result
                return await original(args, context, **kw)

            start = perf_counter()
            with monkeypatch.context() as m:
                m.setattr(crossfade_render, "run_media_process", logged)
                m.setattr(ffmpeg_render, "run_media_process", logged)
                if mode == "retain":
                    m.setattr(crossfade_render, "try_reclaim_join", lambda path: False)
                result = await renderer.render(
                    plan,
                    target,
                    tuple(paths),
                    context,
                    WIDTH,
                    HEIGHT,
                    cues=cues,
                    subtitle_mode="burn",
                    overlays=overlays,
                    watermark="WITNESS",
                )
            elapsed = perf_counter() - start
            assert result["frames"] == 246 and result["videoDuration"] == "41/5"
            assert result["audioStartSeconds"] == "0.000000"
            assert not list(target.glob("*.nut"))
            probe = json.loads(
                tool(
                    ffmpeg.with_name("ffprobe.exe"),
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=time_base:frame=pts",
                    "-of",
                    "json",
                    target / "video.mp4",
                )
            )
            tb = Fraction(probe["streams"][0]["time_base"])
            assert [f["pts"] * tb for f in probe["frames"]] == [
                Fraction(i, 30) for i in range(plan.frames)
            ]
            pcm = tool(ffmpeg, "-i", target / "video.mp4", "-map", "0:a", "-f", "s16le", "-")
            assert any(pcm)
            pcm_hash = hashlib.sha256(pcm).hexdigest()
            scratch = max(sample[2] for sample in samples)
            print(
                f"{mode}: frames={plan.frames} peak_bytes={scratch} time={elapsed:.3f}s "
                f"pcm_bytes={len(pcm)} pcm_sha={pcm_hash} files={result['files']}"
            )
            returncode.append((samples, result["files"], pcm_hash, scratch, commands))
        return returncode

    return asyncio.run(scenario())


def test_hard_cuts_keep_independent_transition_groups(tmp_path, monkeypatch):
    (groups,) = run_local_parity(tmp_path, monkeypatch, ("groups",))
    joins = [name for name, _, _ in groups[0] if name.startswith("join-")]
    assert joins == [f"join-{i:06d}.nut" for i in (1, 3, 5, 7)]


def test_real_rolling_join_reclaims_scratch_without_altering_output(tmp_path, monkeypatch):
    retained, rolling = run_local_parity(tmp_path, monkeypatch, ("retain", "rolling"))
    assert retained[1:3] == rolling[1:3]  # exact MP4, ASS, SRT and decoded PCM SHA256
    assert retained[4] == rolling[4]  # every output-building FFmpeg argv is unchanged
    assert rolling[3] < retained[3]
    retained_inputs = [row for row in retained[0] if row[0].startswith("join-")]
    rolled_inputs = [row for row in rolling[0] if row[0].startswith("join-")]
    assert [sum(p.startswith("join-") for p in paths) for _, paths, _ in retained_inputs] == [
        1,
        2,
        3,
        4,
        5,
        6,
        7,
    ]
    assert [sum(p.startswith("join-") for p in paths) for _, paths, _ in rolled_inputs] == [
        1,
        2,
        2,
        2,
        2,
        2,
        2,
    ]
    assert all(sum(p.startswith("part-") for p in paths) == 8 for _, paths, _ in retained_inputs)
    # Captured just after FFmpeg returns, before releasing the current pair.
    parts_left = [sum(p.startswith("part-") for p in paths) for _, paths, _ in rolled_inputs]
    assert parts_left == [8, 6, 5, 4, 3, 2, 1]


@pytest.mark.parametrize("aborted", [None, ValueError, asyncio.CancelledError])
def test_reclaim_failure_is_advisory_and_never_replaces_the_render_error(
    tmp_path,
    monkeypatch,
    caplog,
    aborted,
):
    plan = RenderPlan(
        tuple(RenderClip(asset(), SourceRange(0, 1_000_000, 10_000_000), 30) for _ in range(4)),
        30,
        (0, 6, 0, 6),
    )
    parts = [tmp_path / f"part-{i}.nut" for i in range(4)]
    for part in parts:
        part.write_bytes(b"part")
    original_unlink = Path.unlink

    def locked_once(self, *args, **kwargs):
        if (
            self.name == "join-000001.nut"
            and sum(
                line.message.startswith("Cannot reclaim temporary transition")
                for line in caplog.records
            )
            == 0
        ):
            raise PermissionError("simulated transient file lock")
        return original_unlink(self, *args, **kwargs)

    async def process(argv, context, **kwargs):
        path = Path(argv[-1])
        path.write_bytes(b"join")
        if aborted and path.name == "join-000003.nut":
            raise aborted("last join failed")
        assert all(p.read_bytes() == b"part" for p in parts)

    monkeypatch.setattr(Path, "unlink", locked_once)
    monkeypatch.setattr(crossfade_render, "run_media_process", process)
    transition = crossfade_render.compose_transitions(
        "ffmpeg",
        plan,
        parts,
        CancellationContext("fake-discard-failure", 10),
    )
    if aborted:
        with pytest.raises(aborted, match="last join failed"):
            asyncio.run(transition)
        assert not list(tmp_path.glob("join-*.nut"))
    else:
        final, remaining = asyncio.run(transition)
        assert final.name == "join-000003.nut"
        assert {p.name for p in remaining} == {"join-000001.nut", "join-000003.nut"}
        for p in remaining:
            p.unlink()
        assert not list(tmp_path.glob("join-*.nut"))
    assert "Cannot reclaim temporary transition" in caplog.text
    assert all(p.read_bytes() == b"part" for p in parts)
