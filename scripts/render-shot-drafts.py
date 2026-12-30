"""Render B diagnostic timelines. Missing rows are solid slates, never borrowed footage."""

import asyncio
import json
import runpy
import sys
from pathlib import Path

import av
import numpy as np

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.media_process import MediaOutputLimit, run_media_process

lib = runpy.run_path(str(Path(__file__).with_name("probe-shot-library.py")))
sha = lib["sha"]


def audio(path):
    with av.open(str(path)) as src:
        assert src.streams.audio[0].rate == 22050
        return np.concatenate([f.to_ndarray().ravel() for f in src.decode(audio=0)]).astype(float)


async def render(folder, game, data):
    path = folder / (game + ".mp4")
    limit = MediaOutputLimit(path.resolve(), 200 * 1024**2)
    args = [
        ".tools/ffmpeg/bin/ffmpeg.exe",
        "-nostdin",
        "-v",
        "error",
        "-n",
        "-filter_complex_threads",
        "2",
    ]
    filters = []
    count = 0
    inputs = 0
    assert sha(Path(data["wav"])) == data["voiceSha"]
    for m in data["sources"].values():
        assert sha(Path(m["sourcePath"])) == m["sha256"] and not m["originSeconds"]["numerator"]
    for i, line in enumerate(data["lines"]):
        assert line["offset"] == count
        n = line["frames"]
        hit = line["B"]["pick"]
        if hit:
            c = hit["clip"]
            m = data["sources"][c["runId"]]
            args += [
                "-threads",
                "1",
                "-ss",
                f"{c['startUs'] / 1e6:.6f}",
                "-t",
                f"{n / 30 + 0.12:.6f}",
                "-i",
                m["sourcePath"],
            ]
            filt = f"[{inputs}:v]fps=30:start_time=0,scale=960:540,setsar=1"
            inputs += 1
        else:
            filt = "color=c=0x26364A:s=960x540:r=30"
        filters.append(f"{filt},format=yuv420p,trim=end_frame={n},setpts=PTS-STARTPTS[v{i}]")
        count += n
    filters.append(
        "".join(f"[v{i}]" for i in range(len(data["lines"])))
        + f"concat=n={len(data['lines'])}:v=1:a=0[v]"
    )
    args += [
        "-i",
        data["wav"],
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[v]",
        "-map",
        f"{inputs}:a",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-threads",
        "6",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-movflags",
        "+faststart",
        "-fs",
        str(limit.max_bytes),
        str(path),
    ]
    await run_media_process(args, CancellationContext("draft", 400), output_limit=limit)
    assert path.stat().st_size < limit.max_bytes
    with av.open(str(path)) as src:
        pts = [f.pts * f.time_base for f in src.decode(video=0)]
    assert len(pts) == count and all(p * 30 == i for i, p in enumerate(pts)), (
        game,
        len(pts),
        count,
    )
    a = audio(Path(data["wav"]))
    b = audio(path)
    assert len(a) <= len(b) < len(a) + 1024
    correlations = [
        float(np.corrcoef(a[x:y], b[x:y])[0, 1])
        for x, y in (row["samples"] for row in data["lines"])
    ]
    assert min(correlations) > 0.90
    return dict(
        schemaVersion=1,
        frames=count,
        video=sha(path),
        correlation=correlations,
        input=sha(folder / "drafts.json"),
    )


async def main(folder):
    p = folder / "drafts.json"
    assert sha(p) == p.with_suffix(".sha256").read_text()
    for game, data in json.loads(p.read_bytes())["games"].items():
        report = folder / (game + ".json")
        if report.exists():
            r = json.loads(report.read_bytes())
            assert (
                sha(report) == report.with_suffix(".sha256").read_text()
                and sha(folder / (game + ".mp4")) == r["video"]
                and r["input"] == sha(p)
            )
            continue
        r = await render(folder, game, data)
        lib["save"](report, r)
        print(game, r["frames"], min(r["correlation"]), flush=True)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
