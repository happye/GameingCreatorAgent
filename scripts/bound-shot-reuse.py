"""Optimistic unique footage bounds for a fixed set of filled narration lines.
A row may split its duration among any allowed subintervals. A source instant
can be counted as unique only once. Min-cut certificates identify bottlenecks.
"""

import runpy
import sys
from collections import defaultdict, deque
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
sha = s["sha"]
read = s["read"]


def merge(spans):
    out = []
    for source, a, b in sorted(spans):
        if a >= b:
            raise ValueError("empty interval")
        if out and out[-1][0] == source and a <= out[-1][2]:
            out[-1] = (source, out[-1][1], max(out[-1][2], b))
        else:
            out.append((source, a, b))
    return out


def capacity(requests):
    cuts = defaultdict(set)
    graph = defaultdict(dict)
    total = sum(x[0] for x in requests.values())

    def connect(a, b, n):
        graph[a][b] = n
        graph[b][a] = 0

    for i, (duration, options) in requests.items():
        connect("source", i, duration)
        for src, a, b in options:
            cuts[src].update((a, b))
    segments = []
    for src, points in cuts.items():
        xs = sorted(points)
        for a, b in zip(xs, xs[1:], strict=False):
            segment = (src, a, b)
            segments.append(segment)
            connect(segment, "sink", b - a)
    for i, (_, options) in requests.items():
        for src, lo, hi in merge(options):
            for piece in segments:
                if piece[0] == src and lo <= piece[1] and piece[2] <= hi:
                    connect(i, piece, total + 1)
    flow = 0
    while True:
        parent = {"source": None}
        queue = deque(["source"])
        while queue and "sink" not in parent:
            u = queue.popleft()
            for v, n in graph[u].items():
                if n > 0 and v not in parent:
                    parent[v] = u
                    queue.append(v)
        if "sink" not in parent:
            break
        size = total
        v = "sink"
        while v != "source":
            u = parent[v]
            size = min(size, graph[u][v])
            v = u
        v = "sink"
        while v != "source":
            u = parent[v]
            graph[u][v] -= size
            graph[v][u] += size
            v = u
        flow += size
    blocked = [i for i in requests if i in parent]
    spans = merge(p for i in blocked for p in requests[i][1])
    claim = sum(requests[i][0] for i in blocked)
    available = sum(b - a for _, a, b in spans)
    assert claim - available == total - flow
    return dict(
        demand=total,
        uniqueUpper=flow,
        repeatLower=total - flow,
        lines=blocked,
        intervals=spans,
        claim=claim,
        available=available,
    )


def interval(clip):
    return (clip["sourceSha256"], clip["startUs"], clip["endUs"])


def analyze(game, plan, original, pools, guard):
    modes = {k: {} for k in ("fixed", "oneSecond", "anchor", "pool", "free")}
    sources = {m["sha256"]: m["durationUs"] for m in plan["sources"].values()}
    for i, row in enumerate(plan["lines"], 1):
        chosen = row["B"]["pick"]
        if not chosen:
            continue
        c = chosen["clip"]
        src, a, b = interval(c)
        length = b - a
        assert 0 <= a < b <= sources[src] and abs(length - row["frames"] * 1e6 / 30) <= 1
        options = [
            interval(hit["clip"])
            for mode in ("hybrid", "semantic")
            for hit in pools[game + "-" + mode]["pool"][i - 1]
        ]
        assert all(
            0 <= start < end <= sources[k] and abs(end - start - length) <= 1
            for k, start, end in options
        )
        fixed = game == "nikki" and i in (16, 31)
        exact = [(src, a, b)]
        if fixed:
            near = anchor = options = exact
        else:
            hit = original["lines"][i - 1]["B"]["pick"]
            assert hit["clip"] == c and (src, a, b) in options
            (item,) = [
                q
                for q in guard
                if q["query"] == row["text"]
                and q["game"] == game
                and q["mode"] == hit["mode"]
                and q["kind"] == "draft"
            ]
            event = item["checks"][hit["rank"] - 1]
            assert event["source"] == src and event["facts"] == hit["facts"]
            lo = max(a, event["start"])
            hi = min(b, event["end"])
            assert lo <= hit["frame"] < hi
            near = [
                (src, max(0, a - 1000000, hi - length), min(sources[src], b + 1000000, lo + length))
            ]
            anchor = [(src, max(0, hi - length), min(sources[src], lo + length))]
        free = [(k, 0, v) for k, v in sources.items()]
        for k, ranges in zip(modes, (exact, near, anchor, options, free), strict=True):
            modes[k][i] = (length, ranges)
    return {k: capacity(req) for k, req in modes.items()}


def main(folder, merged, repeat):
    ref = read(repeat / "repeat.json")
    assert ref["input"] == sha(folder / "drafts.json") and ref["merged"] == sha(
        merged / "drafts.json"
    )
    pools = s["alloc"]["verified"]("s01-pool")
    guard = s["alloc"]["verified"]("s01-guard")
    assert pools["input"] == sha(folder.parent / "s01-guard.json")
    d = read(folder / "drafts.json")
    assert d["pool"] == sha(folder.parent / "s01-pool.json")
    rows = {}
    for name, plan, digest in s["inputs"](folder, merged):
        if name == "nikki":
            continue
        game = "nikki" if name == "merged" else name
        assert digest == ref["rows"][name]["video"]
        data = analyze(game, plan, d["games"][game], pools["results"], guard["rows"])
        assert data["fixed"]["repeatLower"] == ref["rows"][name]["totals"]["all"]
        rows[game] = data
        print(
            game, {k: (round(v["repeatLower"] / 1e6, 3), len(v["lines"])) for k, v in data.items()}
        )
    print(
        {
            k: sum(v[k]["repeatLower"] for v in rows.values()) / 1e6
            for k in next(iter(rows.values()))
        }
    )
    out = Path(mkdtemp(dir=repeat, prefix="capacity-"))
    print(out)
    s["lib"]["save"](
        out / "capacity.json",
        dict(schemaVersion=1, source=sha(repeat / "repeat.json"), pool=d["pool"], rows=rows),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
