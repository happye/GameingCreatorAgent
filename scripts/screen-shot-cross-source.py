"""Local 10 Hz cross-file screen for continuous visual reuse, on the seven historical S01 sources."""

import runpy
import sys
from itertools import combinations
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("check-shot-cross-source.py")))
read, sha = s["s"]["read"], s["s"]["sha"]
save = s["s"]["s"]["lib"]["save"]


def sample(path):
    times = []
    pictures = []
    with av.open(str(path)) as src:
        stream = src.streams.video[0]
        stream.thread_type = "AUTO"
        for f in src.decode(video=0):
            t = int(f.pts * f.time_base * 1000000)
            if t < len(times) * 100000:
                continue
            assert 0 <= t - len(times) * 100000 < 100000
            times.append(t)
            pictures.append(f.to_ndarray(width=48, height=27, format="rgb24"))
    return times, np.stack(pictures)


def compare(a, b):
    def coarse(z):
        return (
            z.reshape(len(z), 9, 3, 16, 3, 3)
            .mean(axis=(2, 4, 5), dtype=np.float32)
            .reshape(len(z), 144)
        )

    x, y = map(coarse, (a, b))
    squared = (x * x).mean(axis=1)[:, None] + (y * y).mean(axis=1)[None, :] - 2 * (x @ y.T) / 144
    matches = []
    for d in range(10 - len(a), len(b) - 9):
        for lo, hi in s["runs"](squared.diagonal(d) < 100):
            if hi - lo < 10:
                continue
            i, j = lo + max(0, -d), lo + max(0, d)
            n = hi - lo
            diff = np.abs(a[i : i + n].astype(np.int16) - b[j : j + n]).mean(axis=(1, 2, 3))
            for left, right in s["runs"](diff < 10):
                if right - left < 10:
                    continue
                first = i + left
                z = a[first : i + right].astype(np.int16)
                motion = float(np.abs(np.diff(z, axis=0)).mean())
                matches.append(
                    dict(
                        i=first,
                        j=j + left,
                        count=right - left,
                        mae=float(diff[left:right].mean()),
                        motion=motion,
                    )
                )
    return sorted(matches, key=lambda x: (-x["count"], x["mae"]))


def main(drafts, transfer):
    guard = s["s"]["s"]["alloc"]["verified"]("s01-guard")
    selected = {c["source"] for r in guard["rows"] for c in r["checks"]}
    sources = {}
    for g in read(drafts / "drafts.json")["games"].values():
        for m in g["sources"].values():
            assert not m["originSeconds"]["numerator"]
            sources[m["sha256"]] = Path(m["sourcePath"])
    receipts = read(transfer / "sources.json")["records"]
    for k in selected - sources.keys():
        p = transfer / (k + ".json")
        assert sha(p) == receipts[k]
        m = read(p)
        assert m["identity"]["origin"] == "0" or m["identity"]["origin"] == 0
        sources[k] = Path(m["path"])
    assert set(sources) == selected
    out = Path(mkdtemp(dir=drafts, prefix="screen-"))
    print(out, flush=True)
    pixels = {}
    times = {}
    for k, path in sorted(sources.items()):
        assert sha(path) == k
        times[k], pixels[k] = sample(path)
        print(k[:7], len(times[k]), flush=True)
    pairs = []
    for a, b in combinations(sorted(pixels), 2):
        hits = compare(pixels[a], pixels[b])
        pairs.append(dict(a=a, b=b, hits=hits))
        if hits:
            print(a[:7], b[:7], len(hits), hits[0], flush=True)
    save(
        out / "screen.json",
        dict(
            schemaVersion=1, input=sha(drafts.parent / "s01-guard.json"), times=times, pairs=pairs
        ),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
