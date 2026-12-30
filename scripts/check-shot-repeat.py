"""T02. Measure previous appearances of the same source time, once per repeat."""

import runpy
import sys
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import mkdtemp


def script(key):
    return runpy.run_path(str(Path(__file__).with_name(key + ".py")))


v = script("review-shot-drafts")
lib = script("probe-shot-library")
alloc = script("compare-shot-allocation")
sha = lib["sha"]
read = v["verified"]


def spans(lines):
    grouped = defaultdict(list)
    for i, r in enumerate(lines, 1):
        if not (pick := r["B"]["pick"]):
            continue
        c = pick["clip"]
        assert abs((c["endUs"] - c["startUs"]) * 30 - r["frames"] * 1000000) <= 30
        grouped[c["sourceSha256"]].append(
            (c["startUs"], c["endUs"], i, r["offset"] * 1000000 - c["startUs"] * 30)
        )
    result = []
    for source, items in grouped.items():
        points = sorted({k for a, b, _, _ in items for k in (a, b)})
        for lo, hi in zip(points, points[1:], strict=False):
            active = [(i, d) for a, b, i, d in items if a <= lo and b >= hi]
            for (prev, p), (now, q) in zip(active, active[1:], strict=False):
                result.append((source, prev, now, lo, hi, p, q))
    return result


def stats(lines):
    segments = spans(lines)
    totals = Counter()
    pairs = defaultdict(list)
    for source, prev, now, lo, hi, p, q in segments:
        assert q > p
        totals["all"] += hi - lo
        if now == prev + 1:
            totals["adjacent"] += hi - lo
        for sec in (5, 10, 20, 30):
            if q - p <= sec * 30000000:
                totals[str(sec)] += hi - lo
        pieces = pairs[source, prev, now, p, q]
        if pieces and pieces[-1][1] == lo:
            pieces[-1][1] = hi
        else:
            pieces.append([lo, hi])
    events = [
        dict(
            source=k,
            prev=i,
            now=j,
            start=lo,
            end=hi,
            first=lo * 30 + p,
            second=lo * 30 + q,
            lag=q - p,
        )
        for (k, i, j, p, q), ranges in pairs.items()
        for lo, hi in ranges
    ]
    picks = [r["B"]["pick"] for r in lines]
    assert totals["all"] == sum(map(alloc["duration"], picks)) - alloc["allocated"](picks)
    return dict(
        totals={k: totals[k] for k in ("all", "adjacent", "5", "10", "20", "30")},
        pairs=sorted(events, key=lambda x: x["second"]),
    )


def inputs(folder, merged):
    base = read(folder / "drafts.json")
    for game, plan in base["games"].items():
        meta = read(folder / (game + ".json"))
        assert meta["input"] == sha(folder / "drafts.json")
        assert meta["video"] == sha(folder / (game + ".mp4"))
        yield game, plan, meta["video"]
    m = read(merged / "drafts.json")
    meta = read(merged / "merged.json")
    assert m["previous"] == sha(folder / "drafts.json") and meta["input"] == sha(
        merged / "drafts.json"
    )
    assert meta["video"] == sha(merged / "nikki.mp4")
    yield "merged", m["games"]["nikki"], meta["video"]


def main(folder, merged):
    rows = {}
    for game, plan, digest in inputs(folder, merged):
        result = stats(plan["lines"])
        rows[game] = dict(**result, video=digest)
        print(
            game,
            {k: round(x / 1e6, 3) for k, x in result["totals"].items()},
            len(result["pairs"]),
            [
                (x["prev"], x["now"], round((x["end"] - x["start"]) / 1e6, 2))
                for x in sorted(result["pairs"], key=lambda x: x["start"] - x["end"])
                if x["lag"] <= 300000000
            ][:4],
        )
    out = Path(mkdtemp(dir=folder, prefix="repeat-"))
    print(out)
    lib["save"](
        out / "repeat.json",
        dict(
            schemaVersion=1,
            input=sha(folder / "drafts.json"),
            merged=sha(merged / "drafts.json"),
            rows=rows,
        ),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
