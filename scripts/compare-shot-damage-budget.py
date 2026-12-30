"""V03. Replay a fixed number of local OCR crops after label search. No reads in selection."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

m = runpy.run_path(str(Path(__file__).with_name("read-shot-located-damage.py")))
s = m["s"]


def spread(candidates, n, loc, starts):
    selected = list(starts)
    while len(selected) < n:
        remaining = candidates - set(selected)

        def priority(i):
            distance = min((abs(loc[i]["us"] - loc[j]["us"]) for j in selected), default=0)
            return distance, loc[i]["score"], -i

        selected.append(max(remaining, key=priority))
    return sorted(selected)


def diverse(candidates, n, loc, features, starts):
    chosen = list(starts)
    while len(chosen) < n:

        def priority(i):
            distance = min(
                (float(np.linalg.norm(features[i] - features[j])) for j in chosen), default=0.0
            )
            return distance, loc[i]["score"], -i

        chosen.append(max(candidates - set(chosen), key=priority))
    return sorted(chosen)


def run(root):
    search = root.parent
    found = s["read"](search / "search.json")
    src = s["read"](search.parents[3] / (found["source"] + ".json"))
    loc = {int(i): x for i, x in found["records"].items()}
    base = set(src["base"])
    anchors = [x["us"] for x in loc.values() if x["us"] in base and x["score"] >= 0.5]
    pool = {
        i
        for i, x in loc.items()
        if x["score"] >= 0.5
        and x["x"] + 261 <= 1920
        and 2 <= x["y"] <= 1046
        and any(abs(x["us"] - t) <= 500000 for t in anchors)
    }
    fixed = sorted(i for i in pool if loc[i]["us"] in base)
    features = {}
    for i, im in s["frames"](search.parents[3], found["source"], pool, 1920, 1080, None):
        x, y = loc[i]["x"], loc[i]["y"]
        a = im[y - 2 : y + 34, x + 167 : x + 261]
        ink = np.clip((a.min(2).astype(float) - 183) * 5, 0, 255).astype(np.uint8)
        feature = (
            av.VideoFrame.from_ndarray(ink, format="gray")
            .to_ndarray(width=47, height=18, format="gray")
            .astype(float)
        )
        features[i] = feature / max(1, np.linalg.norm(feature))
    plans = {"fixed": fixed}
    for n in [len(fixed), len(fixed) + 1, 2 * len(fixed), 4 * len(fixed)]:
        for keep in [False, True] if n > len(fixed) else [False]:
            starts = fixed if keep else []
            name = f"{n}-" + ("keep-" if keep else "")
            plans[name + "score"] = sorted(
                starts
                + sorted(pool - set(starts), key=lambda i: (-loc[i]["score"], i))[: n - len(starts)]
            )
            plans[name + "time"] = spread(pool, n, loc, starts)
            plans[name + "shape"] = diverse(pool, n, loc, features, starts)
    # Join recorded OCR and visual references only after all plans are fixed.
    data = s["read"](search.parent / "bind.json")
    assert found["parent"] == s["sha"](search.parent / "bind.json")
    ref = {int(i): v for g in data["references"].values() for i, v in g.items() if int(i) > 326}
    readings = s["read"](root / "numbers.json")
    assert readings["parent"] == s["sha"](search / "search.json")
    observed = {int(i): x["value"] for i, x in readings["records"].items()}
    assert pool <= observed.keys()
    results = {}
    for name, ids in plans.items():
        assert len(set(ids)) == len(ids)
        good = [i for i in ids if observed[i] is not None and observed[i] == ref.get(i)]
        wrong = [i for i in ids if observed[i] is not None and i not in good]
        values = sorted({observed[i] for i in good})
        lost = sorted(set(results["fixed"]["values"]) - set(values)) if results else []
        results[name] = dict(frames=ids, good=good, wrong=wrong, values=values, lost=lost)
        print(name, len(good), len(wrong), len(values), len(lost))
    out = Path(mkdtemp(dir=root, prefix="budget-"))
    s["s"]["lib"]["save"](
        out / "plans.json",
        dict(
            schemaVersion=1,
            parent=s["sha"](root / "numbers.json"),
            pool=sorted(pool),
            results=results,
        ),
    )
    print(out)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
