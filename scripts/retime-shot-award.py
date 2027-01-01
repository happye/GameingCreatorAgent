"""Balance name and count evidence in a one-second cut, then export again from the real source."""

import asyncio
import runpy
import sys
from itertools import groupby
from pathlib import Path
from tempfile import mkdtemp

v = runpy.run_path(str(Path(__file__).with_name("render-shot-award-studio.py")))
r = v["r"]
read, sha = v["read"], v["sha"]


def longest(indices):
    return max(
        (sum(1 for _ in g) for _, g in groupby(enumerate(indices), key=lambda p: p[1] - p[0])),
        default=0,
    )


def support(t, start, length=30):
    spans = [
        [x - start for x in t[key] if start <= x < start + length] for key in ("names", "numbers")
    ]
    run = list(map(longest, spans))
    counts = list(map(len, spans))
    ordered = all(spans) and max(spans[0]) < min(spans[1])
    return dict(counts=counts, run=run, ordered=ordered)


def choose(t):
    assert t["n"] == 60
    choices = []
    for i in range(31):
        m = support(t, i)
        if not m["ordered"]:
            continue
        cost = (min(m["counts"]), min(m["run"]), sum(m["counts"]), -abs(i - 15))
        choices.append((cost, i, m))
    if not choices:
        return None
    _, i, m = max(choices)
    return dict(start=i, shift=i - 15, estimated=m)


async def main(review, folder):
    summary = read(review / "summary.json")
    assert summary["output"] == sha(folder / "readback.json") and summary["source"] == sha(
        review.parent / "cuts.json"
    )
    await balance(review, folder.parent, summary)


async def balance(review, loc, summary):
    source = read(loc / "locations.json")
    mf, meta = r["hud"]["evidence"](loc.parent)
    src = Path(meta["media"]["sourcePath"])
    assert sha(src) == source["source"]
    i, x, y = source["seed"]
    template = mf.parent / meta["images"][i]["path"]
    assert sha(template) == meta["images"][i]["sha256"]
    patch = r["hud"]["template"](r["hud"]["gray"](template), x, y)
    out = Path(mkdtemp(dir=review, prefix="balance-"))
    print(out, flush=True)
    cuts = {}
    inputs = {}
    for name, t in summary["groups"].items():
        if t["n"] != 60:
            continue
        selected = choose(t)
        if not selected or not selected["shift"]:
            continue
        stem = name.rsplit("-", 1)[0] + "-30"
        base = summary["groups"][stem]
        assert t["expected"] == base["expected"] and t["clip"]["sourceSha256"] == source["source"]
        assert base["clip"]["startUs"] == t["clip"]["startUs"] + 500000
        start = t["clip"]["startUs"] + round(selected["start"] * 1e6 / 30)
        clip = dict(t["clip"], startUs=start, endUs=start + 1000000)
        video = out / (stem + ".mp4")
        await v["render"](video, src, dict(frames=30, clip=clip))
        cuts[stem] = dict(clip=clip, frames=30, sha=sha(video), before=support(base, 0), **selected)
        inputs[stem] = (video, {j: (0, j) for j in range(30)})
        print(stem, selected, flush=True)
    assert inputs
    r["lib"]["save"](
        out / "balance.json", dict(schemaVersion=1, input=sha(review / "summary.json"), cuts=cuts)
    )
    await r["measure"](loc, patch, inputs)


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
