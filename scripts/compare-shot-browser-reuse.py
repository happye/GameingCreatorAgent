"""Compare thumbnail hints to aligned source sequences, preserving separate timing and visual measures."""

import runpy
import sys
from itertools import groupby
from pathlib import Path
from tempfile import mkdtemp

import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))


def sequences(garden, first, second, onset):
    rows, hashes, refs = {}, {}, {}
    for k, x in s["read"](garden / "trace.json")["report"].items():
        hashes[k] = x["sha"]
        rows[k] = [(seg["term"], i) for seg in x["segments"] for i in seg["frames"]]
    for path in (first, second):
        for k, x in s["read"](path / "trace.json")["rows"].items():
            hashes[k] = x["sha"]
            rows[k] = [("fish", i) for i in x["sourceFrames"]]
    for root in onset.iterdir():
        if not (root / "inset.json").exists():
            continue
        data = s["read"](root / "inset.json")
        hashes[root.name + ".mp4"] = data["sha"]
        refs[root.name + ".mp4"] = s["sha"](root / "inset.json")
        rows[root.name + ".mp4"] = [("hud", i) for seg in data["plans"] for i in seg["frames"]]
    return rows, hashes, refs


def compare(garden, first, second, onset, *browsers):
    seq, hashes, refs = sequences(garden, first, second, onset)
    result = []
    inputs = {}
    for folder in browsers:
        doc = s["read"](folder / "browser.json")
        inputs[str(folder)] = s["sha"](folder / "browser.json")
        names = [r["url"][1:] for r in doc["rows"]]
        for name, row in zip(names, doc["rows"], strict=True):
            if name in seq:
                assert hashes[name] == row["choice"]["clip"]["sourceSha256"], name
                if name in refs:
                    inputs[name] = refs[name]
        samples = np.array(doc["result"]["samples"], dtype=float)
        for i, j, hint in doc["result"]["pairs"]:
            a, b = names[i], names[j]
            if a not in seq or b not in seq:
                continue
            pixels = np.abs(samples[i] - samples[j]).mean(axis=1)
            assert bool(hint) == bool(np.all(pixels < 6))
            matching = [v == u for v, u in zip(seq[a], seq[b], strict=True)]
            longest = max((len(list(g)) for k, g in groupby(matching) if k), default=0)
            result.append(
                dict(
                    a=a,
                    b=b,
                    pixels=pixels.tolist(),
                    current=bool(hint),
                    two=int((pixels < 6).sum()) >= 2,
                    total=sum(matching),
                    longest=longest,
                    n=len(matching),
                )
            )
    for size in (157, 158, 270):
        group = [x for x in result if x["n"] == size]
        print(size, len(group))
        for horizon in (30, 90):
            correct = [x for x in group if x["longest"] >= horizon]
            print(
                horizon,
                len(correct),
                [
                    (
                        arm,
                        sum(x[arm] for x in correct),
                        sum(x[arm] for x in group if x["longest"] < horizon),
                    )
                    for arm in ("current", "two")
                ],
            )
    out = Path(mkdtemp(dir=browsers[0], prefix="timing-"))
    s["s"]["lib"]["save"](
        out / "timing.json",
        dict(
            schemaVersion=1,
            inputs=inputs,
            reference=[s["sha"](f / "trace.json") for f in (garden, first, second)],
            results=result,
        ),
    )
    print(out)


if __name__ == "__main__":
    compare(*map(Path, sys.argv[1:]))
