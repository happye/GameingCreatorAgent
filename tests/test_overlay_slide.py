"""Check left-edge entry in the native MP4 renderer and the transparent MOV handoff."""

import asyncio
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from gamingcreator.application.providers import CancellationContext
from gamingcreator.application.rendering import RenderClip, RenderPlan
from gamingcreator.domain.creation_overlays import CreationOverlays, OverlayItem
from gamingcreator.domain.time import SourceRange
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.ffmpeg_render import FfmpegCreationRenderer
from gamingcreator.infrastructure.overlay_assets import OverlayAssetLibrary, resolve_overlay_assets
from gamingcreator.infrastructure.overlay_handoff import render_overlay_layers

TOOLS = Path(__file__).resolve().parents[1] / ".tools/ffmpeg/bin"
WIDTH, HEIGHT, FPS = 320, 180, 30


def _run(*args):
    return subprocess.run(
        [str(TOOLS / "ffmpeg.exe"), "-v", "error", "-nostdin", *args],
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout


def _right_edges(path, alpha):
    raw = _run("-i", str(path), "-vf", "format=rgba", "-threads", "1", "-f", "rawvideo", "-")
    stride = WIDTH * HEIGHT * 4
    assert len(raw) % stride == 0
    # A row inside the navy plate, above all glyphs. Test odd-pixel placement.
    result = []
    for offset in range(0, len(raw), stride):
        i = offset + 15 * WIDTH * 4
        values = raw[i + (3 if alpha else 0) : i + WIDTH * 4 : 4]
        result.append(
            max((x for x, v in enumerate(values) if (v > 128 if alpha else v < 120)), default=-1)
        )
    return result


async def _scene(root):
    tools = root / ".tools/ffmpeg/bin"
    tools.mkdir(parents=True)
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        shutil.copy2(TOOLS / name, tools / name)
    source = root / "white.mp4"
    _run("-f", "lavfi", "-i", "color=white:s=320x180:r=30:d=1", "-pix_fmt", "yuv420p", str(source))
    ctx = CancellationContext("slide-oracle", 90)
    library = OverlayAssetLibrary(root)
    moving = await library.register_text("卡片", preset="game-slide")
    still = await library.register_text("卡片", preset="game")
    assert moving.sprite_sha256 == still.sprite_sha256
    assert moving.receipt_sha256 != still.receipt_sha256
    item = OverlayItem(
        "a" * 32,
        "text",
        3,
        23,
        531,
        611,
        4000,
        0,
        0,
        moving.asset_id,
        moving.receipt_sha256,
        moving.text,
    )
    for duration in (1, 2, 3, 4):
        with pytest.raises(ValueError, match="5 帧"):
            resolve_overlay_assets(
                library, CreationOverlays((replace(item, end_frame=3 + duration),))
            )
    short = replace(item, overlay_id="b" * 32, start_frame=23, end_frame=28)
    single = replace(
        item,
        overlay_id="c" * 32,
        start_frame=28,
        end_frame=29,
        asset_id=still.asset_id,
        asset_receipt_sha256=still.receipt_sha256,
    )
    overlays = CreationOverlays((item, short, single))
    assets = resolve_overlay_assets(library, overlays)
    media = await FfmpegMediaProcessor(root).probe(source, ctx)
    plan = RenderPlan((RenderClip(media, SourceRange(0, 1_000_000, media.duration_us), 30),), FPS)
    result = await FfmpegCreationRenderer(root).render(
        plan,
        root / "out",
        (source,),
        ctx,
        WIDTH,
        HEIGHT,
        overlays=overlays,
    )
    assert result["overlays"] == overlays.to_json() and result["frames"] == 30
    assert "timed text/image overlays" in result["limitations"]
    assert "no overlays" not in result["limitations"]
    target = root / "layers"
    target.mkdir()
    layers = await render_overlay_layers(
        tools, target, overlays, assets, 30, FPS, WIDTH, HEIGHT, ctx
    )
    return _right_edges(result["video"], False), [_right_edges(p, True) for p in layers]


def test_slide_and_short_card_match_prores_and_one_frame_static_is_preserved(tmp_path):
    if not (TOOLS / "ffmpeg.exe").is_file():
        pytest.skip("Project FFmpeg is unavailable")
    movie, (main, short, still) = asyncio.run(_scene(tmp_path))
    assert len(movie) == 30 and [len(main), len(short), len(still)] == [20, 5, 1]
    assert 138 <= still[0] <= 144
    assert movie[:3] == [-1] * 3 and movie[-1] == -1
    assert main[0] == short[0] == -1
    for actual, entry in ((main, 9), (short, 2)):
        for frame, edge in enumerate(actual):
            remaining = max(0, entry - frame)
            delta = (2 * 145 * remaining**2 + entry**2) // (2 * entry**2)
            assert abs(edge - max(-1, still[0] - delta)) <= 1
    expected = main + short + still
    assert all(abs(a - b) <= 2 for a, b in zip(movie[3:29], expected, strict=True))
