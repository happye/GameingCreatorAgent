"""Render the product ASS glyph masks on neutral grey at the actual frame clock."""

import asyncio
import runpy
import sys
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp

import av

from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.creation_subtitles import SubtitleCue
from gamingcreator.infrastructure.ffmpeg_render import _burn_ass, _filter_path, burn_events
from gamingcreator.infrastructure.media_process import MediaOutputLimit, run_media_process

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read, sha = s["read"], s["sha"]


def script(plan, lanes):
    cues = tuple(
        SubtitleCue(Fraction(r["offset"], 30), Fraction(r["offset"] + r["frames"], 30), r["text"])
        for r in plan["lines"]
    )
    events = list(burn_events(cues))
    assert len(events) == len(cues) and all(e[3] == 0 for e in events)
    layout = [(*e[:3], k) for e, k in zip(events, lanes, strict=True)]
    return _burn_ass(cues, 960, 540, layout=layout)


async def encode(path, ass, n, video=None):
    limit = MediaOutputLimit(path.resolve(), 100 * 1024**2)
    source = (
        ["-f", "lavfi", "-i", "color=c=gray:s=960x540:r=30"]
        if video is None
        else ["-i", str(video)]
    )
    codec = (
        ["-an", "-c:v", "ffv1", "-pix_fmt", "gray"]
        if video is None
        else [
            "-c:a",
            "copy",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
        ]
    )
    args = [
        ".tools/ffmpeg/bin/ffmpeg.exe",
        "-nostdin",
        "-v",
        "error",
        "-n",
        *source,
        "-vf",
        ("ass=filename=" + _filter_path(ass.resolve()) if ass is not None else "null"),
        *(["-frames:v", str(n)] if video is None else []),
        *codec,
        "-fs",
        str(limit.max_bytes),
        str(path),
    ]
    await run_media_process(args, CancellationContext("subtitle-evidence", 360), output_limit=limit)
    assert path.stat().st_size < limit.max_bytes
    with av.open(str(path)) as src:
        pts = [round(f.pts * f.time_base * 30) for f in src.decode(video=0)]
        assert pts == list(range(n))


async def main(folder):
    out = Path(mkdtemp(dir=folder, prefix="lanes-"))
    print(out, flush=True)
    d = read(folder.parent / "drafts.json")
    for game in ("atom", "town"):
        plan = d["games"][game]
        n = sum(r["frames"] for r in plan["lines"])
        paths = []
        for k in range(3):
            ass = out / f"{game}-{k}.ass"
            ass.write_text(script(plan, [k] * len(plan["lines"])), encoding="utf8")
            video = ass.with_suffix(".mkv")
            await encode(video, ass, n)
            paths.append(dict(file=video.name, sha=sha(video), subtitle=sha(ass)))
            print(game, k, video.stat().st_size, flush=True)
        s["lib"]["save"](
            out / (game + ".json"),
            dict(schemaVersion=1, source=sha(folder.parent / "drafts.json"), paths=paths),
        )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
