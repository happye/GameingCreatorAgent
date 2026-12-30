"""T03. Export matched diagnostic clips and recover the same value field after encoding."""

import asyncio
import runpy
import sys
from dataclasses import asdict
from pathlib import Path
from statistics import median
from tempfile import mkdtemp

import av
import numpy as np

from gamingcreator.infrastructure.media_process import MediaOutputLimit, run_media_process

m = runpy.run_path(str(Path(__file__).with_name("read-shot-located-damage.py")))
s, d = m["s"], m["d"]
SPANS = ((373, 454), (540, 599))
IDS = [i for a, z in SPANS for i in range(a, z)]


def filter_for(row, scale):
    x, y = row
    cuts = []
    for i, (a, z) in enumerate(SPANS):
        cuts.append(f"[v{i}]trim=start_frame={a}:end_frame={z},setpts=N/(30*TB)[s{i}]")
    base = "[0:v]split=2[v0][v1];" + ";".join(cuts) + ";[s0][s1]concat=n=2:v=1:a=0,setpts=N/(30*TB)"
    if scale == 0:
        return base + ",scale=1280:720[out]"
    w, h = 282 * scale, 44 * scale
    return (
        base
        + f",split=2[back][src];[back]scale=1280:720[small];[src]crop=282:44:{x - 10}:{y - 8},scale={w}:{h}:flags=lanczos,pad=iw+4:ih+4:2:2:0xE4CD93[panel];[small][panel]overlay=32:32[out]"
    )


def extract(path, row, scale, out):
    x, y = row
    paths = []
    meta = []
    with av.open(str(path)) as src:
        assert not src.streams.audio
        for j, f in enumerate(src.decode(video=0)):
            assert f.pts * f.time_base * 30 == j and (f.width, f.height) == (1280, 720)
            im = f.to_ndarray(format="rgb24")
            if scale:
                left = 34 + 177 * scale
                top = 34 + 6 * scale
                cut = im[top : top + 36 * scale, left : left + 94 * scale]
            else:
                cut = im[
                    round((y - 2) * 2 / 3) : round((y + 34) * 2 / 3),
                    round((x + 167) * 2 / 3) : round((x + 261) * 2 / 3),
                ]
            if cut.shape[:2] != (36, 94):
                cut = av.VideoFrame.from_ndarray(
                    np.ascontiguousarray(cut), format="rgb24"
                ).to_ndarray(width=94, height=36, format="rgb24")
            if IDS[j] in (380, 422, 585):
                s["write"](out / f"check-{scale}-{IDS[j]}.png", im)
            for mode, a in d["number_views"](cut):
                if mode == "native":
                    continue
                p = out / f"{scale}-{j}-{mode}.png"
                s["write"](p, a)
                paths.append(p)
                meta.append((IDS[j], mode))
    assert j + 1 == len(IDS)
    return paths, meta


async def export(out, src, row, scale):
    path = out / f"damage-{scale}.mp4"
    limit = MediaOutputLimit(path.resolve(), 16 * 1024**2)
    filt = filter_for(row, scale)
    args = [
        ".tools/ffmpeg/bin/ffmpeg.exe",
        "-nostdin",
        "-loglevel",
        "error",
        "-n",
        "-i",
        src["path"],
        "-filter_complex",
        filt,
        "-map",
        "[out]",
        "-an",
        "-r",
        "30",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-fs",
        str(limit.max_bytes),
        str(path),
    ]
    await run_media_process(args, d["CancellationContext"]("hud-export", 150), output_limit=limit)
    assert path.stat().st_size < limit.max_bytes
    paths, meta = extract(path, row, scale, out)
    result = await d["WindowsOcrEngine"](out).recognize(
        paths, ("en-US",), d["CancellationContext"]("hud-read", 300)
    )
    assert not result.failed and len(result.readings) == len(paths)
    rows = {i: dict(us=src["times"][i], data={}) for i in IDS}
    for reading in result.readings:
        i, mode = meta[reading.index]
        text = "".join(x["text"] for x in asdict(reading)["lines"]).replace(" ", "")
        rows[i]["data"][mode] = dict(text=text, sha=s["sha"](paths[reading.index]))
    for r in rows.values():
        r["value"] = m["m"]["parse"](r, 2)
    return dict(
        schemaVersion=1,
        source=src["identity"]["source"],
        file=path.name,
        sha=s["sha"](path),
        filter=filt,
        rows=rows,
    )


async def run(root, reference):
    loc = s["read"](root / "search.json")
    src = s["read"](root.parents[3] / (loc["source"] + ".json"))
    assert s["sha"](Path(src["path"])) == loc["source"]
    with av.open(src["path"]) as video:
        assert video.streams.video[0].average_rate == 30
    assert all(abs(src["times"][i] - src["times"][0] - i * 1e6 / 30) < 1 for i in IDS)
    positions = [x for x in loc["records"].values() if x["score"] >= 0.6 and x["us"] in src["base"]]
    row = tuple(int(median(x[k] for x in positions)) for k in ("x", "y"))
    out = Path(mkdtemp(dir=root, prefix="export-"))
    print(out, row, flush=True)
    ref = s["read"](reference / "bind.json")
    assert ref["parent"] == s["sha"](root.parents[1] / "fields.json")
    labels = {int(k): v for g in ref["references"].values() for k, v in g.items() if int(k) > 326}
    assert labels.keys() <= set(IDS)
    for scale in (0, 1, 2):
        result = await export(out, src, row, scale)
        result["reference"] = s["sha"](reference / "bind.json")
        result["search"] = s["sha"](root / "search.json")
        s["s"]["lib"]["save"](out / f"scale-{scale}.json", result)
        got = {i: x["value"] for i, x in result["rows"].items() if x["value"] is not None}
        ok = [i for i, v in got.items() if labels.get(i) == v]
        print(
            scale,
            len(ok),
            len({got[i] for i in ok}),
            [(i, v, labels.get(i)) for i, v in got.items() if i not in ok],
            flush=True,
        )


if __name__ == "__main__":
    asyncio.run(run(*map(Path, sys.argv[1:])))
