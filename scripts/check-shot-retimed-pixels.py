"""Inspect the effects of retiming on delivered pixels, independent of the plan's overlap totals."""

import runpy
import sys
from pathlib import Path

import av
import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read = s["read"]
sha = s["sha"]


def frames(path):
    with av.open(str(path)) as src:
        return np.stack(
            [f.to_ndarray(width=96, height=54, format="gray") for f in src.decode(video=0)]
        )


def deltas(img):
    return np.abs(np.diff(img.astype(np.int16), axis=0)).mean(axis=(1, 2))


def inspect(images, events):
    results = []
    for e in events:
        if e["lag"] > 600000000:
            continue
        a, b = [round(e[k] / 1000000) for k in ("first", "second")]
        n = int((e["end"] - e["start"]) * 30 // 1000000)
        if n < 3:
            continue
        # First and last frames can round onto neighbouring clips.
        x = images[a + 1 : a + n - 1].astype(np.int16)
        candidates = []
        for offset in (-1, 0, 1):
            y = images[b + 1 + offset : b + n - 1 + offset]
            if len(y) != len(x):
                continue
            diff = np.abs(x - y).mean(axis=(1, 2))
            candidates.append((float(np.median(diff)), offset, float(np.percentile(diff, 95))))
        median, offset, high = min(candidates)
        results.append(
            dict(
                prev=e["prev"], now=e["now"], a=a, b=b, n=n, median=median, offset=offset, p95=high
            )
        )
    return results


def main(root, merged):
    folder = root.parents[2]
    draft = read(root / "drafts.json")
    h = read(root.parent / "handles.json")
    assert draft["handles"] == sha(root.parent / "handles.json")
    prior = read(root.parents[1] / "repeat.json")
    assert h["source"] == sha(root.parents[1] / "repeat.json")
    results = {}
    for key, plan in draft["games"].items():
        name = "merged" if key == "nikki" else key
        oldfile = (merged if key == "nikki" else folder) / (key + ".mp4")
        newfile = root / (key + ".mp4")
        old = prior["rows"][name]
        new = h["results"][name]["30"]
        report = read(root / (key + ".json"))
        assert report["input"] == sha(root / "drafts.json")
        assert sha(oldfile) == old["video"] and sha(newfile) == report["video"]
        x, y = frames(oldfile), frames(newfile)
        assert x.shape == y.shape and len(x) == report["frames"]
        before, after = inspect(x, old["pairs"]), inspect(y, new["pairs"])
        checks = []
        for number, us in new["edits"].items():
            line = plan["lines"][int(number) - 1]
            a = line["offset"]
            b = a + line["frames"]
            j = round(us * 30 / 1e6)
            first = max(a, a - j)
            last = min(b, b - j)
            shared = np.abs(y[first:last].astype(np.int16) - x[first + j : last + j]).mean(
                axis=(1, 2)
            )
            extra = (b - j - 1, b) if j > 0 else (a, a - j + 1)
            change = deltas(y[slice(*extra)])
            checks.append(
                dict(
                    line=int(number),
                    shift=j,
                    start=a,
                    end=b,
                    median=float(np.median(shared)),
                    peak=float(change.max()),
                    jump=extra[0] + int(np.argmax(change)) + 1,
                )
            )
        print(
            key,
            [(len(z), sum(p["median"] < 8 for p in z)) for z in (before, after)],
            max(r["median"] for r in checks),
            [(r["line"], round(r["peak"], 1)) for r in checks if r["peak"] > 28],
            flush=True,
        )
        results[key] = dict(
            old=old["video"], new=report["video"], checks=checks, before=before, after=after
        )
    s["lib"]["save"](
        root / "pixels.json",
        dict(schemaVersion=1, source=sha(root / "drafts.json"), results=results),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
