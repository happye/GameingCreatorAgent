"""Audit short intervals against the actual black ranges, retaining the original counts."""

import asyncio
import json
import runpy
import sys
from bisect import bisect_left
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.shot_boundaries import detect_shot_boundaries
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.ffmpeg_shots import FfmpegShotDetector

m = runpy.run_path(str(Path(__file__).with_name("compare-shot-transfer.py")))
read, sha = m["read"], m["sha"]


async def one(path, source, edges, variants, group):
    context = CancellationContext("shot-origin", 900)
    asset = await FfmpegMediaProcessor(Path.cwd()).probe(path, context)
    assert asset.sha256 == source
    detector = FfmpegShotDetector(Path.cwd())
    samples = await detector.samples(asset, context)
    d = asset.duration_us
    limits = detect_shot_boundaries(samples.cuts, samples.transitions, d)
    actual = sorted({t for x in limits.shots for t in (x.start_us, x.end_us) if 0 < t < d})
    assert actual == edges, source
    spans = {(x.start_us, x.end_us) for x in limits.shots}
    black = [(x.start_us, x.end_us) for x in limits.black]
    video = next(x for x in asset.streams if x.kind == "video")
    first = int((video.start_seconds - asset.origin_seconds) * 1000000)
    rows = []
    for i, (a, b) in enumerate(zip([0, *edges], [*edges, d], strict=True)):
        if b - a > 500000:
            continue
        kind = (
            "prefix"
            if b <= first
            else "black"
            if any(lo <= a and b <= hi for lo, hi in black)
            else "shot"
            if (a, b) in spans
            else "other"
        )
        hits = {
            k: bisect_left(v["times"], a) < bisect_left(v["times"], b) for k, v in variants.items()
        }
        rows.append(dict(index=i, start=a, end=b, kind=kind, hits=hits))
    print(
        group,
        source[:7],
        len(rows),
        [sum(r["kind"] == k for r in rows) for k in ("shot", "black", "prefix", "other")],
        flush=True,
    )
    return dict(
        path=path.as_posix(),
        group=group,
        first=first,
        rows=rows,
        black=black,
        detector=asdict(detector.identity),
        version=asset.probe_version,
    )


async def main(root):
    prior = read(root / "prior.json")
    new = read(root / "preserve.json")
    old = m["s"]["alloc"]["verified"]("v02")
    assert prior["input"] == sha(m["s"]["alloc"]["W"] / "v02.json")
    controls = read(root.parent / "arms.json")
    assert new["controls"] == sha(root.parent / "arms.json")
    index = read(root.parents[1] / "sources.json")
    assert controls["source"] == sha(root.parents[1] / "sources.json")
    out = Path(mkdtemp(dir=root, prefix="intervals-"))
    print(out, flush=True)
    data = {}
    gate = asyncio.Semaphore(2)

    async def inspect(path, key, edges, variants, group):
        if not variants["fixed"]["short"][1]:
            return
        async with gate:
            result = await one(path, key, edges, variants, group)
            assert len(result["rows"]) == variants["fixed"]["short"][1]
            m["s"]["lib"]["save"](
                out / (key + ".json"), dict(schemaVersion=1, source=key, **result)
            )
            data[key] = sha(out / (key + ".json"))

    jobs = []
    for key, r in new["rows"].items():
        path = root.parents[1] / (key + ".json")
        assert sha(path) == index["records"][key]
        q = read(path)
        v = controls["rows"][key]
        jobs.append(
            inspect(
                Path(q["path"]),
                key,
                q["edges"],
                dict(**r, fixed=v["fixed"], previous=v["missingGuard"]),
                "transfer",
            )
        )
    for k, v in prior["rows"].items():
        row = old["results"][k]
        path = next(Path("artifacts/test04/runs").glob(k + "*/media/media-manifest.json"))
        assert sha(path) == row["manifest"]
        jobs.append(
            inspect(
                Path(json.loads(path.read_bytes())["media"]["sourcePath"]),
                row["source"],
                row["edges"],
                v,
                "prior",
            )
        )
    await asyncio.gather(*jobs)
    m["s"]["lib"]["save"](
        out / "audit.json",
        dict(
            schemaVersion=1,
            records=data,
            prior=sha(root / "prior.json"),
            transfer=sha(root / "preserve.json"),
        ),
    )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
