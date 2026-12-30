"""Ordered selection with hard preservation of baseline shot coverage and source windows."""

import runpy
import sys
from bisect import bisect_left, bisect_right
from itertools import accumulate
from pathlib import Path
from tempfile import mkdtemp

m = runpy.run_path(str(Path(__file__).with_name("compare-shot-transfer.py")))
read, sha = m["read"], m["sha"]


def optimize(item, radius=200000):
    base = item["base"]
    times = item["times"]
    duration = item["identity"]["duration"]
    edges = item["edges"]
    points = [0, *edges, duration]
    shots = list(zip(points, points[1:], strict=False))
    short = [b - a <= 500000 for a, b in shots]
    mandatory = m["present"](base, shots)
    prefix = list(accumulate((i in mandatory for i in range(len(shots))), initial=0))
    # Minimize missed short shots, then changes, distance from new shot centers and movement.
    costs = {None: ((0, 0, 0, 0), -1)}
    back = []
    for t in base:
        lo = t - radius
        hi = t + radius
        lo = max(lo, t // 500000 * 500000)
        hi = min(hi, t // 500000 * 500000 + 499999)
        nxt = {}
        links = {}
        for x in times[bisect_left(times, lo) : bisect_right(times, hi)]:
            j = bisect_right(edges, x)
            best = None
            for last, (cost, k) in costs.items():
                if last is None:
                    if x > 750000:
                        continue
                elif not 100000 <= x - last <= 750000:
                    continue
                if j > k and prefix[j] != prefix[k + 1]:
                    continue
                gain = int(j != k and short[j])
                center = abs(2 * x - points[j] - points[j + 1]) if j not in mandatory else 0
                value = (
                    cost[0] - gain,
                    cost[1] + int(t != x),
                    cost[2] + center,
                    cost[3] + abs(t - x),
                )
                if best is None or value < best:
                    best = value
                    links[x] = last
            if best is not None:
                nxt[x] = (best, j)
        costs = nxt
        back.append(links)
    end = min(
        (cost, x)
        for x, (cost, j) in costs.items()
        if prefix[-1] == prefix[j + 1] and duration - x <= 750000
    )[1]
    selected = []
    for links in reversed(back):
        selected.append(end)
        end = links[end]
    return selected[::-1]


def fill(item, ts):
    edges = [0, *item["edges"], item["identity"]["duration"]]
    times = item["times"]
    result = ts.copy()
    for a, b in zip(edges, edges[1:], strict=False):
        if b - a > 500000 or bisect_left(ts, a) != bisect_left(ts, b):
            continue
        opts = [
            t
            for t in times[bisect_left(times, a) : bisect_left(times, b)]
            if bisect_left(result, t + 100000) == bisect_right(result, t - 100000)
        ]
        if opts:
            result.insert(bisect_left(result, a), min(opts, key=lambda x: abs(2 * x - a - b)))
    return result


def main(folder):
    controls = read(folder / "arms.json")
    index = read(folder.parent / "sources.json")
    assert controls["source"] == sha(folder.parent / "sources.json")
    out = Path(mkdtemp(dir=folder, prefix="preserve-"))
    print(out, flush=True)
    rows = {}
    for key, digest in index["records"].items():
        path = folder.parent / (key + ".json")
        assert sha(path) == digest
        item = read(path)
        base = controls["rows"][key]["fixed"]
        assert base["times"] == item["base"]
        choices = optimize(item)
        wide = optimize(item, 250000)
        variants = {
            "guard": choices,
            "wide": wide,
            "add": fill(item, item["base"]),
            "guardAdd": fill(item, choices),
        }
        rows[key] = {}
        for k, ts in variants.items():
            r = m["report"](item, ts)
            assert not r["lost"] and not r["longLost"] and not r["windows"][0]["lost"]
            if k in ("guard", "wide"):
                assert len(ts) == len(item["base"])
            rows[key][k] = r
    m["summarize"](rows)
    m["s"]["lib"]["save"](
        out / "preserve.json", dict(schemaVersion=1, controls=sha(folder / "arms.json"), rows=rows)
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
