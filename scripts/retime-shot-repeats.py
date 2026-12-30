"""Shift only handles around the already selected evidence. Keep diagnostic renders separate."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
lib = s["lib"]
read = s["read"]
alloc = s["alloc"]


def shifts(c, lo, hi, duration, limit):
    # Retain the entire intersection of the chosen event and the original cut.
    a, b = c["startUs"], c["endUs"]
    assert a < hi and b > lo
    for j in range(-limit, limit + 1):
        delta = round(j * 1000000 / 30)
        if j == 0 or (
            0 <= a + delta <= max(a, lo) and min(b, hi) <= b + delta <= duration - 100000
        ):
            yield delta


def move(row, d):
    pick = row["B"]["pick"]
    c = pick["clip"]
    clip = dict(c, startUs=c["startUs"] + d, endUs=c["endUs"] + d)
    return dict(row, B=dict(row["B"], pick=dict(pick, clip=clip)))


def choices(game, plan, guard, limit):
    key = "nikki" if game == "merged" else game
    result = []
    for i, r in enumerate(plan["lines"], 1):
        hit = r["B"]["pick"]
        if not hit or (key == "nikki" and i in (16, 31)):
            result.append([0])
            continue
        (item,) = [
            q
            for q in guard
            if q["query"] == r["text"]
            and q["game"] == key
            and q["mode"] == hit["mode"]
            and q["kind"] == "draft"
        ]
        label = item["checks"][hit["rank"] - 1]
        c = hit["clip"]
        assert label["source"] == c["sourceSha256"] and label["facts"] == hit["facts"]
        assert max(label["start"], c["startUs"]) <= hit["frame"] < min(label["end"], c["endUs"])
        result.append(
            list(
                shifts(
                    c,
                    label["start"],
                    label["end"],
                    plan["sources"][c["runId"]]["durationUs"],
                    limit,
                )
            )
        )
    return result


def solve(lines, options):
    reference = s["stats"](lines)["totals"]

    def evaluate(current, ds):
        cur = s["stats"](current)["totals"]
        if any(v > reference[k] for k, v in cur.items()):
            return None
        return (cur["20"], cur["10"], cur["adjacent"], cur["all"], sum(map(abs, ds)))

    current = list(lines)
    ds = [0] * len(lines)
    cost = evaluate(current, ds)
    while True:
        best = cost
        for i, opts in enumerate(options):
            for d in opts:
                if ds[i] == d:
                    continue
                trial = current.copy()
                trial[i] = move(lines[i], d)
                adj = ds.copy()
                adj[i] = d
                candidate = evaluate(trial, adj)
                if candidate is not None and candidate < best:
                    best = candidate
                    update = trial, adj
        if cost == best:
            break
        current, ds = update
        cost = best
    return current, ds


def main(folder, merged, repeats):
    guard = alloc["verified"]("s01-guard")
    record = read(repeats / "repeat.json")
    assert (
        lib["sha"](folder / "drafts.json") == record["input"]
        and lib["sha"](merged / "drafts.json") == record["merged"]
    )
    results = {}
    for game, plan, digest in s["inputs"](folder, merged):
        if game == "nikki":
            continue
        if game == "merged":
            original = read(folder / "drafts.json")["games"]["nikki"]
            for i, (line, old) in enumerate(zip(plan["lines"], original["lines"], strict=True), 1):
                if i in (16, 31):
                    continue
                assert all(line[k] == old[k] for k in ("offset", "frames", "text"))
                assert (line["B"]["pick"] or {}).get("clip") == (old["B"]["pick"] or {}).get("clip")
                line["B"] = old["B"]
        base = record["rows"][game]
        assert digest == base["video"] and s["stats"](plan["lines"])["totals"] == base["totals"]
        results[game] = {}
        for limit in [15, 30]:
            opts = choices(game, plan, guard["rows"], limit)
            current, ds = solve(plan["lines"], opts)
            after = s["stats"](current)
            edits = {str(i): d for i, d in enumerate(ds, 1) if d}
            results[game][str(limit)] = dict(edits=edits, **after)
            print(
                game,
                limit,
                edits,
                {k: round(v / 1e6, 3) for k, v in after["totals"].items()},
                flush=True,
            )
    out = Path(mkdtemp(dir=repeats, prefix="handles-"))
    print(out)
    lib["save"](
        out / "handles.json",
        dict(
            schemaVersion=1,
            source=lib["sha"](repeats / "repeat.json"),
            guard=lib["sha"](folder.parent / "s01-guard.json"),
            results=results,
        ),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
