"""Pairwise lower bounds on the longest reuse when retaining selected event evidence."""

import runpy
import sys
from itertools import combinations, product
from pathlib import Path
from tempfile import mkdtemp

rt = runpy.run_path(str(Path(__file__).with_name("retime-shot-repeats.py")))
read, sha = rt["read"], rt["lib"]["sha"]


def bounds(clip, lo, hi, duration):
    a, b = clip["startUs"], clip["endUs"]
    assert 0 <= a < b <= duration and a < hi and b > lo
    length = b - a
    # Relax video clock margins and frame quantization. A looser domain has a valid lower bound.
    return max(0, min(b, hi) - length), min(max(a, lo), duration - length)


def overlap(a, b, x, y):
    return max(0, min(a + x, b + y) - max(a, b))


def smallest(a, b, x, y):
    return min(overlap(i, j, x, y) for i, j in product(a, b))


def records(game, base, revised, guard):
    result = []
    for i, (old, new) in enumerate(zip(base["lines"], revised["lines"], strict=True), 1):
        assert all(old[k] == new[k] for k in ("text", "offset", "frames"))
        p, q = old["B"]["pick"], new["B"]["pick"]
        if not p:
            assert not q
            continue
        a, b = p["clip"], q["clip"]
        start = a["startUs"]
        length = a["endUs"] - start
        assert a["sourceSha256"] == b["sourceSha256"] and b["endUs"] - b["startUs"] == length
        source = base["sources"][a["runId"]]
        assert source["sha256"] == a["sourceSha256"]
        if game == "nikki" and i in (16, 31):
            lo = hi = start
        else:
            (row,) = [
                row
                for row in guard
                if row["query"] == old["text"]
                and row["game"] == game
                and row["mode"] == p["mode"]
                and row["kind"] == "draft"
            ]
            label = row["checks"][p["rank"] - 1]
            assert label["source"] == a["sourceSha256"] and label["facts"] == p["facts"]
            lo, hi = bounds(a, label["start"], label["end"], source["durationUs"])
        current = b["startUs"]
        assert lo <= current <= hi and abs(current - start) <= 1000000, (game, i, lo, current, hi)
        result.append(
            dict(
                index=i,
                source=a["sourceSha256"],
                length=length,
                original=[start] * 2,
                current=[current] * 2,
                trimmed=sorted([start, current]),
                second=[max(lo, start - 1000000), min(hi, start + 1000000)],
                free=[lo, hi],
            )
        )
    return result


def measure(items):
    keys = ("original", "current", "trimmed", "second", "free")
    pairs = []
    for a, b in combinations(items, 2):
        if a["source"] != b["source"]:
            continue
        result = {k: smallest(a[k], b[k], a["length"], b["length"]) for k in keys}
        assert result["current"] >= result["trimmed"] >= result["second"] >= result["free"]
        if max(result.values()):
            pairs.append(dict(i=a["index"], j=b["index"], **result))
    for k in keys:
        print(
            k,
            max((round(t[k] / 1e6, 4), t["i"], t["j"]) for t in pairs),
            [sum(t[k] >= n * 1000000 for t in pairs) for n in (1, 3, 5)],
        )
    return pairs


def main(guarded, retimed, merged):
    base = guarded.parents[2]
    paths = [p / "drafts.json" for p in (base, merged, retimed, guarded)]
    original, repair, shifted, final = [read(p)["games"] for p in paths]
    for i in (16, 31):
        original["nikki"]["lines"][i - 1] = repair["nikki"]["lines"][i - 1]
    guard = rt["alloc"]["verified"]("s01-guard")["rows"]
    results = {}
    for game, plan in original.items():
        print(game)
        items = records(game, plan, (shifted | final)[game], guard)
        results[game] = dict(items=items, pairs=measure(items))
    out = Path(mkdtemp(dir=guarded, prefix="limits-"))
    rt["lib"]["save"](
        out / "limits.json",
        dict(
            schemaVersion=1,
            inputs=[sha(p) for p in paths],
            guard=sha(base.parent / "s01-guard.json"),
            results=results,
        ),
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
