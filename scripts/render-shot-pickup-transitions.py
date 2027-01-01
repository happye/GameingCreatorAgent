"""Render five verified silent pickup cuts with Studio's production transition compositor."""

import asyncio
import runpy
import sys
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp

import av

from gamingcreator.application.providers import CancellationContext
from gamingcreator.application.rendering import RenderClip, RenderPlan
from gamingcreator.domain.time import SourceRange
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.ffmpeg_render import FfmpegCreationRenderer

r = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
read, sha = r["verified"], r["sha"]


async def inputs(root):
    report = read(root / "comparison.json")
    sources = sorted(
        (t for t in report["groups"].values() if t["retained"]), key=lambda x: x["clip"]["startUs"]
    )
    assert len(sources) == 5
    assets = []
    for t in sources:
        path = (root / t["url"]).resolve()
        assert path.parent.is_relative_to(Path(".cache/scratch/shot95").resolve())
        receipt = read(
            path.parent
            / ("balance.json" if (path.parent / "balance.json").exists() else "later.json")
        )
        assert sha(path) == receipt["cuts"][t["name"]]["sha"]
        asset = await FfmpegMediaProcessor(Path.cwd()).probe(
            path, CancellationContext("pickup", 60)
        )
        assert asset.duration_us == 1000000
        assets.append(asset)
    return sources, assets


async def export(out, key, assets, count, overlap, effect):
    plan = RenderPlan(
        tuple(
            RenderClip(
                a,
                SourceRange(0, a.duration_us, a.duration_us),
                count,
                Fraction(a.duration_us * 30, 1000000 * count),
            )
            for a in assets
        ),
        30,
        (0,) + (overlap,) * 4,
        ("cut",) + (effect,) * 4,
    )
    rendered = await FfmpegCreationRenderer(Path.cwd()).render(
        plan, out / key, tuple(a.source_path for a in assets), CancellationContext("pickup", 300)
    )
    target = Path(rendered["video"])
    with av.open(str(target)) as src:
        pts = [f.pts * f.time_base for f in src.decode(video=0)]
        assert len(pts) == plan.frames and all(t * 30 == j for j, t in enumerate(pts))
    with av.open(str(target)) as src:
        samples = sum(f.samples for f in src.decode(audio=0))
        assert abs(samples - plan.frames * 1600) <= 1600
    info = dict(
        frames=plan.frames,
        start=plan.start_frames,
        length=count,
        overlap=overlap,
        effect=effect,
        samples=samples,
        sha=sha(target),
    )
    print(key, plan.frames, samples, flush=True)
    r["lib"]["save"](out / (key + ".json"), info)
    return info


async def normal_inputs(later, sources):
    data = read(later / "later.json")
    assert data["input"] == sha(later.parent / "cuts.json")
    assets = []
    for t in sources:
        name = t["name"].rsplit("-", 1)[0] + "-60"
        cut = data["cuts"][name]
        clip = cut["clip"]
        assert clip["sourceSha256"] == t["clip"]["sourceSha256"]
        assert clip["startUs"] <= t["clip"]["startUs"] < t["clip"]["endUs"] <= clip["endUs"]
        path = (later.parent if cut["reused"] else later) / (name + ".mp4")
        assert sha(path) == cut["sha"]
        asset = await FfmpegMediaProcessor(Path.cwd()).probe(
            path.resolve(), CancellationContext("normal", 60)
        )
        assert asset.duration_us == 2000000
        assets.append(asset)
    return assets


async def main(root, loc, resume=None, later=None):
    out = resume or Path(mkdtemp(dir=Path(".cache/scratch/shot95"), prefix="transitions-"))
    print(out, flush=True)
    sources, assets = await inputs(root)
    source = read(loc / "locations.json")
    assert all(t["clip"]["sourceSha256"] == source["source"] for t in sources)
    mf, m = r["hud"]["evidence"](loc.parent)
    i, x, y = source["seed"]
    path = mf.parent / m["images"][i]["path"]
    assert sha(path) == m["images"][i]["sha256"]
    patch = r["hud"]["template"](r["hud"]["gray"](path), x, y)
    plan = dict(
        schemaVersion=1,
        input=sha(root / "comparison.json"),
        digests=[a.sha256 for a in assets],
        sources=sources,
    )
    if not (out / "plan.json").exists():
        r["lib"]["save"](out / "plan.json", plan)
    assert read(out / "plan.json") == plan
    items = {}
    if later:
        assets = await normal_inputs(later, sources)
        plan.update(digests=[a.sha256 for a in assets], later=sha(later / "later.json"))
        r["lib"]["save"](out / "normal-inputs.json", plan)
        m = await export(out, "normal", assets, 60, 0, "cut")
        items["normal"] = (out / "normal" / "video.mp4", {j: (0, j) for j in range(m["frames"])})
        await r["measure"](loc, patch, items)
        return
    for key, duration, overlap, effect in [
        ("direct", 30, 0, "cut"),
        ("fade", 30, 6, "crossfade"),
        ("wipe", 30, 6, "wipeleft"),
        ("slow", 60, 0, "cut"),
    ]:
        target = out / key / "video.mp4"
        if (out / (key + ".json")).exists():
            m = read(out / (key + ".json"))
            assert sha(target) == m["sha"] and (m["length"], m["overlap"], m["effect"]) == (
                duration,
                overlap,
                effect,
            )
        else:
            m = await export(out, key, assets, duration, overlap, effect)
        items[key] = (target, {j: (0, j) for j in range(m["frames"])})
    await r["measure"](loc, patch, items)


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
