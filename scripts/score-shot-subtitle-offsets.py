"""Check fixed lane policies on unseen offsets. Never re-optimize from their OCR."""

import runpy
import sys
from pathlib import Path

import av

s = runpy.run_path(str(Path(__file__).with_name("score-shot-subtitle-space.py")))
read, sha = s["read"], s["sha"]


def main(root):
    peer = root.parent
    folder = peer.parent
    mask = folder.parent
    all_results = {}
    for game in ("atom", "town"):
        p = game + ".json"
        baseline = read(folder / p)
        frames = read(root / p)
        selected = read(peer / p)
        masks = read(mask / p)
        assert frames["frozen"] == sha(peer / p) and selected["source"] == sha(folder / p)
        assert masks["source"] == frames["source"] and sha(mask / p) == baseline["inputs"][1]
        assert frames["engine"] == read(mask.parent / p)["engine"]
        rows = frames["rows"]
        old = {r["frame"] for r in baseline["rows"]}
        assert not old.intersection(r["frame"] for r in rows)
        by_id = {r["frame"]: r for r in rows}
        for r in rows:
            assert sha(root / r["file"]) == r["sha"]
            r.update(hits=[], boxes=s["boxes"](r))
        for item in masks["paths"]:
            path = mask / item["file"]
            assert sha(path) == item["sha"]
            with av.open(str(path)) as src:
                for j, f in enumerate(src.decode(video=0)):
                    if j not in by_id:
                        continue
                    assert round(f.pts * f.time_base * 30) == j
                    r = by_id[j]
                    r["hits"].append(s["overlap"](f, r["boxes"]))
        cases = {**baseline["plans"], "ties": selected["plan"]}
        stats = {}
        for k, plan in cases.items():
            hits = [r["hits"][plan["lanes"][r["line"] - 1]] for r in rows]
            stats[k] = dict(
                count=sum(x >= 12 for x in hits),
                pixels=sum(hits),
                changes=plan["changes"],
                cases=[(r["line"], r["slot"]) for r, h in zip(rows, hits, strict=True) if h >= 12],
            )
            print(game, k, stats[k]["count"], sum(hits), plan["changes"], flush=True)
        all_results[game] = dict(input=sha(root / p), rows=rows, stats=stats)
    s["s"]["s"]["lib"]["save"](root / "results.json", dict(schemaVersion=1, results=all_results))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
