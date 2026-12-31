"""Minimize the maximum shared source interval under relaxed continuous cut handles."""

import runpy
import sys
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from tempfile import mkdtemp

b = runpy.run_path(str(Path(__file__).with_name("bound-shot-long-reuse.py")))


def schedule(items, key, limit):
    # For cuts longer than limit, remove limit from their right ends. The remaining
    # intervals must be disjoint. Shorter cuts cannot violate the maximum.
    jobs = sorted(
        (r[key][0], r[key][1], r["length"] - limit, r["index"])
        for r in items
        if r["length"] > limit
    )

    @lru_cache(None)
    def search(mask):
        if not mask:
            return (0, ())
        # Split at the last job. Its earliest possible start uses the earliest
        # finish of the subset before it. A forced successor disqualifies a tail.
        members = [i for i in range(len(jobs)) if mask >> i & 1]
        latest_release = max(jobs[i][0] + jobs[i][2] for i in members)
        best = None
        for i in members:
            lo, hi, duration, number = jobs[i]
            if hi < latest_release and any(jobs[j][0] + jobs[j][2] > hi for j in members if j != i):
                continue
            prior = search(mask ^ (1 << i))
            if prior is None:
                continue
            start = max(lo, prior[0])
            if start > hi:
                continue
            finish = start + duration
            if best is None or finish < best[0]:
                best = finish, prior[1] + ((number, start),)
        return best

    result = search((1 << len(jobs)) - 1)
    if result is None:
        return None
    return {r["index"]: r[key][0] for r in items} | dict(result[1])


def trial(items, key, limit):
    plan = {}
    for src in sorted({r["source"] for r in items}):
        part = schedule([r for r in items if r["source"] == src], key, limit)
        if part is None:
            return None
        plan.update(part)
    return plan


def solve(items, key):
    left = -1
    right = max(r["length"] for r in items)
    while left + 1 < right:
        mid = (left + right) // 2
        if trial(items, key, mid) is None:
            left = mid
        else:
            right = mid
    plan = trial(items, key, right)
    assert all(r[key][0] <= plan[r["index"]] <= r[key][1] for r in items)
    actual = max(
        (
            b["overlap"](plan[x["index"]], plan[y["index"]], x["length"], y["length"])
            for x, y in combinations(items, 2)
            if x["source"] == y["source"]
        ),
        default=0,
    )
    assert right == actual
    return dict(minimum=right, starts={str(i): v for i, v in plan.items()})


def main(root):
    path = root / "limits.json"
    results = {}
    for game, x in b["read"](path)["results"].items():
        results[game] = {}
        for key in ("trimmed", "second", "free"):
            record = solve(x["items"], key)
            pair = max(e[key] for e in x["pairs"])
            assert pair <= record["minimum"]
            results[game][key] = dict(**record, pair=pair)
            print(game, key, pair, record["minimum"], flush=True)
    out = Path(mkdtemp(dir=root, prefix="joint-"))
    b["rt"]["lib"]["save"](
        out / "joint.json", dict(schemaVersion=1, input=b["sha"](path), results=results)
    )
    print(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
