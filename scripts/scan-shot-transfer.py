"""V02 transfer: probe project clocks and shot edges on L01 assets outside Test 04."""

import asyncio
import runpy
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter

import av

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.ffmpeg_shots import IDENTITY

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read = s["read"]
sha = s["sha"]


def timeline(asset):
    times = []
    base = []
    last = None
    with av.open(str(asset.source_path)) as src:
        v = src.streams.video[0]
        v.thread_count = 4
        v.thread_type = "AUTO"
        for f in src.decode(video=0):
            ts = f.pts * f.time_base
            us = int((ts - asset.origin_seconds) * 1000000)
            if not 0 <= us < asset.duration_us:
                continue
            times.append(us)
            if last is None or ts - last >= 0.5:
                base.append(us)
                last = ts
    return times, base


async def collect(item, folder, out, detector):
    key = item["source"]
    p = folder / (key + ".json")
    assert item["checkpoint"] == sha(p)
    prior = read(p)
    path = Path(item["path"])
    processor = FfmpegMediaProcessor(Path.cwd())
    t = perf_counter()
    asset = await processor.probe(path, CancellationContext("transfer-probe", 300))
    assert asset.sha256 == key
    target = out / (key + ".json")
    identity = dict(
        schemaVersion=1,
        source=key,
        origin=str(asset.origin_seconds),
        duration=asset.duration_us,
        probe=asset.probe_version,
        detector=detector,
        clock=prior["timeBase"],
        sample="first-then-exact-half-second-v1",
    )
    if target.exists():
        assert read(target)["identity"] == identity
        return
    edges = await processor.shot_edges(asset, CancellationContext("transfer-edges", 900))
    times, base = await asyncio.to_thread(timeline, asset)
    assert times == sorted(set(times)) and times and base
    assert sha(path) == key
    elapsed = perf_counter() - t
    print(key[:8], len(times), len(edges), len(base), round(elapsed, 1), flush=True)
    s["lib"]["save"](
        target,
        dict(
            schemaVersion=1,
            identity=identity,
            path=path.as_posix(),
            edges=edges,
            times=times,
            base=base,
            seconds=elapsed,
        ),
    )


async def main(library, out=None):
    folder = library.parent
    old = s["alloc"]["verified"]("v02")
    test = {r["source"] for r in old["results"].values()}
    items = [x for x in read(library)["assets"] if x["source"] not in test]
    assert len(items) == len({r["source"] for r in items}) == 17
    if not out:
        out = Path(mkdtemp(dir=folder, prefix="transfer-"))
    print(out, flush=True)
    detector = asdict(IDENTITY)
    gate = asyncio.Semaphore(2)

    async def one(x):
        async with gate:
            await collect(x, folder, out, detector)

    results = await asyncio.gather(*(one(x) for x in items), return_exceptions=True)
    for x, result in zip(items, results, strict=True):
        if isinstance(result, Exception):
            print(x["source"][:8], repr(result), flush=True)
    if any(isinstance(x, Exception) for x in results):
        raise RuntimeError("Incomplete scan. Resume with output directory.")
    s["lib"]["save"](
        out / "sources.json",
        dict(
            schemaVersion=1,
            library=sha(library),
            baseline=sha(folder.parent / "v02.json"),
            records={x["source"]: sha(out / (x["source"] + ".json")) for x in items},
        ),
    )


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
