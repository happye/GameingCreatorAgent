"""Re-score Atom reuse on a separate visual time axis; keep both media identities intact."""

import runpy
import sys
from itertools import combinations
from pathlib import Path
from tempfile import mkdtemp

swap = runpy.run_path(str(Path(__file__).with_name("compare-shot-long-swaps.py")))
read, sha = swap["read"], swap["sha"]


def projection(c, offsets):
    delta = offsets[c["sourceSha256"]]
    # Only this ephemeral copy enters interval arithmetic. No player uses the visual axis.
    return dict(c, sourceSha256="visual", startUs=c["startUs"] + delta, endUs=c["endUs"] + delta)


def score(lines, offsets):
    copies = []
    for r in lines:
        p = r["B"]["pick"]
        copies.append(
            dict(r, B=dict(pick=dict(p, clip=projection(p["clip"], offsets)))) if p else r
        )
    m = swap["measure"](copies)
    pairs = []
    for (i, a), (j, b) in combinations(enumerate(copies, 1), 2):
        if not a["B"]["pick"] or not b["B"]["pick"]:
            continue
        x, y = a["B"]["pick"]["clip"], b["B"]["pick"]["clip"]
        start = max(x["startUs"], y["startUs"])
        end = min(x["endUs"], y["endUs"])
        if end - start >= 1000000:
            pairs.append(
                dict(
                    i=i,
                    j=j,
                    start=start,
                    end=end,
                    cross=lines[i - 1]["B"]["pick"]["clip"]["sourceSha256"]
                    != lines[j - 1]["B"]["pick"]["clip"]["sourceSha256"],
                )
            )
    return dict(metrics=m, pairs=pairs)


def main(root, base, guarded):
    doc = read(root / "cross.json")
    assert doc["draft"] == sha(base / "drafts.json") and doc["input"] == sha(
        root.parent / "swaps.json"
    )
    report = read(root.parent / "swaps.json")
    limit = root.parents[1] / "limits.json"
    assert report["input"] == sha(limit)
    setup = read(limit)
    assert (
        setup["inputs"][-1] == sha(guarded / "drafts.json") and setup["inputs"][0] == doc["draft"]
    )
    data = report["results"]["atom"]
    alignment = doc["matches"][0]
    assert (alignment["a"], alignment["b"], alignment["n"]) == (306, 0, 1642)
    offsets = {doc["old"]["sourceSha256"]: 0, doc["new"]["sourceSha256"]: 10200000}
    plans = {}
    for name, path in [("original", base), ("current", guarded)]:
        lines = read(path / "drafts.json")["games"]["atom"]["lines"]
        plans[name] = score(lines, offsets)
        print(
            name,
            plans[name]["metrics"],
            len(plans[name]["pairs"]),
            sum(t["cross"] for t in plans[name]["pairs"]),
        )
    assert swap["measure"](lines) == data["base"]
    options = []
    ref = plans["current"]["metrics"]
    for idx, row in enumerate(data["options"]):
        k = row["index"] - 1
        trial = lines.copy()
        trial[k] = dict(lines[k], B=dict(pick=row["choice"]))
        m = score(trial, offsets)["metrics"]
        stable = all(m[key] <= ref[key] for key in ref)
        options.append(
            dict(option=idx, index=k + 1, eligible=row["eligible"], stable=stable, metrics=m)
        )
        if row["choice"]["clip"] == doc["new"] and k == 23:
            plans["proposed"] = score(trial, offsets)
            print("proposed", m)
    for group in (
        options,
        [x for x in options if x["eligible"]],
        [x for x in options if x["eligible"] and x["stable"]],
    ):
        wins = [x for x in group if x["metrics"]["longest"] < ref["longest"]]
        print(len(group), len(wins), sorted({x["index"] for x in wins}))
    items = []
    modes = ("trimmed", "second", "free")
    for t in setup["results"]["atom"]["items"]:
        delta = offsets[t["source"]]
        items.append(
            dict(
                index=t["index"],
                source="visual",
                length=t["length"],
                **{k: [v + delta for v in t[k]] for k in modes},
            )
        )
    bounds = {key: swap["s"]["solve"](items, key) for key in modes}
    print({k: r["minimum"] for k, r in bounds.items()})
    out = Path(mkdtemp(dir=root, prefix="visual-"))
    swap["r"]["lib"]["save"](
        out / "visual.json",
        dict(
            schemaVersion=1,
            input=sha(root / "cross.json"),
            offsets=offsets,
            plans=plans,
            options=options,
            bounds=bounds,
        ),
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
