"""Score only intervals retained as shots by the project detector, preserving every baseline frame."""

import runpy
import sys
from bisect import bisect_left, bisect_right
from pathlib import Path

m = runpy.run_path(str(Path(__file__).with_name("compare-shot-transfer.py")))
read, sha = m["read"], m["sha"]


def add_missing(rows, base, times):
    result = base.copy()
    added = []
    for r in rows:
        if r["kind"] != "shot":
            continue
        a, b = r["start"], r["end"]
        if bisect_left(result, a) != bisect_left(result, b):
            continue
        options = [
            t
            for t in times[bisect_left(times, a) : bisect_left(times, b)]
            if bisect_left(result, t + 100000) == bisect_right(result, t - 100000)
        ]
        if not options:
            continue
        chosen = min(options, key=lambda t: abs(2 * t - a - b))
        result.insert(bisect_left(result, chosen), chosen)
        added.append(chosen)
    return result, added


def main(root):
    audit = read(root / "audit.json")
    prior = read(root.parent / "prior.json")
    transfer = read(root.parent / "preserve.json")
    assert (
        sha(root.parent / "prior.json") == audit["prior"]
        and sha(root.parent / "preserve.json") == audit["transfer"]
    )
    records = {}
    for k, digest in audit["records"].items():
        p = root / (k + ".json")
        assert sha(p) == digest
        data = read(p)
        records[k] = data
    folder = root.parents[2]
    index = read(folder / "sources.json")
    controls = read(root.parent.parent / "arms.json")
    assert transfer["controls"] == sha(root.parent.parent / "arms.json") and controls[
        "source"
    ] == sha(folder / "sources.json")
    summary = {}
    for group in ["prior", "transfer"]:
        rows = [r for v in records.values() if v["group"] == group for r in v["rows"]]
        baseline = prior["rows"] if group == "prior" else controls["rows"]
        assert len(rows) == sum(x["fixed"]["short"][1] for x in baseline.values())
        extra = {}
        if group == "transfer":
            for k, record in records.items():
                if record["group"] != group:
                    continue
                p = folder / (k + ".json")
                assert sha(p) == index["records"][k]
                item = read(p)
                ts, added = add_missing(record["rows"], item["base"], item["times"])
                assert set(item["base"]) <= set(ts)
                result = m["report"](item, ts)
                assert (
                    not result["lost"]
                    and not result["longLost"]
                    and not any(r["lost"] for r in result["windows"])
                )
                for r in record["rows"]:
                    r["hits"]["selective"] = bisect_left(ts, r["start"]) < bisect_left(ts, r["end"])
                if added:
                    extra[k] = added
        else:
            for r in rows:
                # The original four sources have no uncovered nonblack shot.
                assert r["kind"] != "shot" or r["hits"]["fixed"]
                r["hits"]["selective"] = r["hits"]["fixed"]
        kinds = {}
        for kind in ("shot", "prefix", "black"):
            subset = [r for r in rows if r["kind"] == kind]
            kinds[kind] = dict(
                total=len(subset),
                hits={k: sum(r["hits"][k] for r in subset) for k in rows[0]["hits"]},
            )
        assert sum(v["total"] for v in kinds.values()) == len(rows)
        summary[group] = dict(
            kinds=kinds, extra=extra, base=sum(v["fixed"]["count"] for v in baseline.values())
        )
        print(group, kinds["shot"], extra)
    m["s"]["lib"]["save"](
        root / "score.json", dict(schemaVersion=1, source=sha(root / "audit.json"), summary=summary)
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
