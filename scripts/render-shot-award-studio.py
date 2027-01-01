"""Render the actual distinct study cuts as silent diagnostic video, then read their own pixels."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.media_process import MediaOutputLimit, run_media_process

r = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
sha, read = r["sha"], r["verified"]


async def render(path, src, record):
    n = record["frames"]
    limit = MediaOutputLimit(path.resolve(), 16 * 1024**2)
    args = [
        ".tools/ffmpeg/bin/ffmpeg.exe",
        "-nostdin",
        "-loglevel",
        "error",
        "-n",
        "-ss",
        str(record["clip"]["startUs"] / 1e6),
        "-t",
        str(n / 30 + 0.2),
        "-i",
        str(src),
        "-an",
        "-vf",
        f"fps=30,scale=1280:720,setsar=1,trim=end_frame={n},setpts=PTS-STARTPTS",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-fs",
        str(limit.max_bytes),
        str(path),
    ]
    await run_media_process(args, CancellationContext("award", 120), output_limit=limit)
    assert path.stat().st_size < limit.max_bytes
    with av.open(str(path)) as movie:
        pts = [f.pts * f.time_base for f in movie.decode(video=0)]
        assert len(pts) == n and all(t * 30 == j for j, t in enumerate(pts))


async def main(root, loc, previous=None):
    d = read(root / "study.json")
    assert d["input"] == sha(root.parent / "sentences.json")
    source = read(loc / "locations.json")
    mf, meta = r["hud"]["evidence"](loc.parent)
    src = Path(meta["media"]["sourcePath"])
    assert sha(src) == source["source"] == d["source"]["run"]["sourceSha256"]
    i, x, y = source["seed"]
    template = mf.parent / meta["images"][i]["path"]
    assert sha(template) == meta["images"][i]["sha256"]
    patch = r["hud"]["template"](r["hud"]["gray"](template), x, y)
    if previous:
        record = read(previous / "cuts.json")
        assert record["input"] == sha(root / "study.json")
        inputs = {}
        for key, x in record["cuts"].items():
            path = previous / (key + ".mp4")
            assert sha(path) == x["sha"]
            inputs[key] = (path, {i: (0, i) for i in range(x["frames"])})
        await r["measure"](loc, patch, inputs)
        return
    out = Path(mkdtemp(dir=root, prefix="render-"))
    print(out, flush=True)
    cuts = {}
    inputs = {}
    for row in d["results"]:
        if not row["hit"]:
            continue
        key = row["hit"] + "-" + str(row["frames"])
        if key in cuts:
            assert cuts[key]["clip"] == row["clip"]
            continue
        path = out / (key + ".mp4")
        await render(path, src, row)
        cuts[key] = dict(clip=row["clip"], frames=row["frames"], sha=sha(path))
        inputs[key] = (path, {i: (0, i) for i in range(row["frames"])})
    r["lib"]["save"](
        out / "cuts.json", dict(schemaVersion=1, input=sha(root / "study.json"), cuts=cuts)
    )
    await r["measure"](loc, patch, inputs)


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
