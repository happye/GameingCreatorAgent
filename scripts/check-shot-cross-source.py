"""Look for aligned duplicate footage hidden behind distinct file identities in the Atom swap."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))


def images(plan, clip):
    m = plan["sources"][clip["runId"]]
    path = Path(m["sourcePath"])
    assert s["sha"](path) == clip["sourceSha256"] == m["sha256"]
    with av.open(str(path)) as src:
        t = src.streams.video[0]
        assert t.average_rate == 30 and t.start_time == 0 and m["originSeconds"]["numerator"] == 0
        pics = []
        for i, f in enumerate(src.decode(video=0)):
            assert abs(f.pts * f.time_base * 30 - i) < 0.01
            pics.append(f.to_ndarray(width=192, height=108, format="rgb24"))
    return np.stack(pics)


def runs(hits):
    ns = np.flatnonzero(np.diff(np.r_[False, hits, False]))
    return zip(ns[::2].tolist(), ns[1::2].tolist(), strict=True)


def scan(a, b):
    def features(arr):
        return (
            arr.reshape(len(arr), 9, 12, 16, 12, 3)
            .mean(axis=(2, 4, 5), dtype=np.float32)
            .reshape(len(arr), -1)
        )

    x, y = map(features, (a, b))
    squared = (
        (x * x).mean(axis=1)[:, None] + (y * y).mean(axis=1)[None, :] - 2 * (x @ y.T) / x.shape[1]
    )
    matches = []
    for d in range(12 - len(a), len(b) - 11):
        for lo, hi in runs(squared.diagonal(d) < 100):
            if hi - lo < 12:
                continue
            i, j = lo + max(0, -d), lo + max(0, d)
            n = hi - lo
            delta = np.abs(a[i : i + n].astype(np.int16) - b[j : j + n]).mean(axis=(1, 2, 3))
            for left, right in runs(delta < 10):
                if right - left >= 12:
                    matches.append(
                        dict(
                            a=i + left,
                            b=j + left,
                            n=right - left,
                            mae=float(delta[left:right].mean()),
                        )
                    )
    return sorted(matches, key=lambda m: (-m["n"], m["mae"]))


def main(root, drafts):
    swap = s["read"](root / "swaps.json")["results"]["atom"]
    (choice,) = [
        x
        for x in swap["options"]
        if x["stable"] and x["eligible"] and x["metrics"]["longest"] < swap["base"]["longest"]
    ]
    data = s["read"](drafts / "drafts.json")["games"]["atom"]
    target = choice["index"]
    old = data["lines"][target - 1]["B"]["pick"]["clip"]
    new = choice["choice"]["clip"]
    assert old["sourceSha256"] != new["sourceSha256"]
    a, b = images(data, old), images(data, new)
    matches = scan(a, b)
    out = Path(mkdtemp(dir=root, prefix="cross-"))
    print(out, len(matches), matches[:3])
    left, right = [round(c["startUs"] * 30 / 1e6) for c in (old, new)]
    shot = np.vstack(
        [np.hstack(img[start + 15 : start + 210 : 30]) for img, start in [(a, left), (b, right)]]
    )
    s["write"](out / "cuts.png", shot)
    s["s"]["lib"]["save"](
        out / "cross.json",
        dict(
            schemaVersion=1,
            input=s["sha"](root / "swaps.json"),
            draft=s["sha"](drafts / "drafts.json"),
            old=old,
            new=new,
            matches=matches,
        ),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
